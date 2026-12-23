from datetime import timedelta

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError

from .models import (
    LeaveBalance,
    LeaveBalanceTransaction,
    LeaveCancellationRequest,
    LeavePolicy,
    LeaveRequest,
    LeaveRequestYearAllocation,
    EmployeeProfile,
    PublicHoliday,
)
from .permissions import is_admin


class WorkflowConflict(APIException):
    status_code = 409
    default_detail = 'The leave request state does not allow this action.'
    default_code = 'workflow_conflict'


def calculate_year_allocations(start_date, end_date, policy):
    if end_date < start_date:
        raise ValidationError({
            'end_date': 'End date cannot be before start date.',
        })
    if not policy.allow_past_dates and start_date < timezone.localdate():
        raise ValidationError({
            'start_date': 'Leave cannot start in the past.',
        })

    holidays = set()
    if not policy.count_public_holidays:
        holidays = set(
            PublicHoliday.objects.filter(
                date__range=(start_date, end_date),
            ).values_list('date', flat=True)
        )

    allocations = {}
    current_date = start_date
    while current_date <= end_date:
        is_weekend = current_date.weekday() >= 5
        is_excluded_holiday = (
            not policy.count_public_holidays and current_date in holidays
        )
        if (policy.count_weekends or not is_weekend) and not is_excluded_holiday:
            allocations[current_date.year] = (
                allocations.get(current_date.year, 0) + 1
            )
        current_date += timedelta(days=1)

    if not allocations:
        raise ValidationError({
            'start_date': 'The requested range contains no chargeable leave days.',
        })
    return allocations


def calculate_requested_days(start_date, end_date, policy):
    return sum(calculate_year_allocations(start_date, end_date, policy).values())


def submit_leave_request(*, employee, leave_type, start_date, end_date, reason):
    policy, _ = LeavePolicy.objects.get_or_create(singleton_id=1)
    allocations = calculate_year_allocations(start_date, end_date, policy)
    with transaction.atomic():
        leave_request = LeaveRequest.objects.create(
            employee=employee,
            leave_type=leave_type,
            start_date=start_date,
            end_date=end_date,
            requested_days=sum(allocations.values()),
            reason=reason,
        )
        LeaveRequestYearAllocation.objects.bulk_create([
            LeaveRequestYearAllocation(
                leave_request=leave_request,
                year=year,
                days=days,
            )
            for year, days in allocations.items()
        ])
    return leave_request


def validate_no_approved_overlap(leave_request):
    has_overlap = LeaveRequest.objects.filter(
        employee_id=leave_request.employee_id,
        status=LeaveRequest.Status.APPROVED,
        start_date__lte=leave_request.end_date,
        end_date__gte=leave_request.start_date,
    ).exclude(pk=leave_request.pk).select_for_update().exists()
    if has_overlap:
        raise ValidationError({
            'start_date': 'This request overlaps an approved leave request.',
        })


def validate_leave_balances(leave_request, balances):
    balances_by_year = {balance.year: balance for balance in balances}
    allocations = list(leave_request.year_allocations.all())
    if (
        not allocations
        or sum(allocation.days for allocation in allocations)
        != leave_request.requested_days
    ):
        raise ValidationError({
            'balance': 'The yearly leave allocation is inconsistent.',
        })

    for allocation in allocations:
        balance = balances_by_year.get(allocation.year)
        if balance is None:
            raise ValidationError({
                'balance': (
                    f'No leave balance is configured for {allocation.year}.'
                ),
            })
        if (
            balance.employee_id != leave_request.employee_id
            or balance.leave_type_id != leave_request.leave_type_id
        ):
            raise ValidationError({
                'balance': 'The leave balance does not match this request.',
            })
        if balance.available < allocation.days:
            raise ValidationError({
                'balance': (
                    f'Insufficient leave balance for {allocation.year}.'
                ),
            })
    return balances_by_year


def _lock_leave_request(leave_request_id):
    return get_object_or_404(
        LeaveRequest.objects.select_for_update().select_related(
            'employee',
            'leave_type',
        ),
        pk=leave_request_id,
    )


def _require_assigned_manager(manager, employee_id):
    if manager.pk == employee_id:
        raise PermissionDenied('Managers cannot review their own leave.')

    manager_profile = EmployeeProfile.objects.select_for_update().filter(
        user_id=manager.pk,
        role=EmployeeProfile.Role.MANAGER,
    ).first()
    employee_profile = EmployeeProfile.objects.select_for_update().filter(
        user_id=employee_id,
    ).first()
    if (
        manager_profile is None
        or employee_profile is None
        or employee_profile.manager_id != manager_profile.pk
    ):
        raise PermissionDenied('This employee is not assigned to this manager.')
    return employee_profile


def _require_cancellation_reviewer(reviewer, employee_id):
    if reviewer.pk == employee_id:
        raise PermissionDenied('Users cannot review their own cancellation.')
    if is_admin(reviewer):
        profile = EmployeeProfile.objects.select_for_update().filter(
            user_id=employee_id,
        ).first()
        if profile is None:
            raise WorkflowConflict('The employee profile is not configured.')
        return profile
    return _require_assigned_manager(reviewer, employee_id)


def _locked_year_allocations_and_balances(leave_request):
    allocations = list(
        LeaveRequestYearAllocation.objects.select_for_update()
        .filter(leave_request=leave_request)
        .order_by('year')
    )
    balances = list(
        LeaveBalance.objects.select_for_update()
        .filter(
            employee_id=leave_request.employee_id,
            leave_type_id=leave_request.leave_type_id,
            year__in=[allocation.year for allocation in allocations],
        )
        .order_by('year')
    )
    return allocations, balances


def approve_leave_request(*, leave_request_id, manager):
    with transaction.atomic():
        leave_request = _lock_leave_request(leave_request_id)
        if leave_request.status != LeaveRequest.Status.PENDING:
            raise WorkflowConflict()
        _require_assigned_manager(manager, leave_request.employee_id)

        validate_no_approved_overlap(leave_request)
        allocations, balances = _locked_year_allocations_and_balances(leave_request)
        balances_by_year = validate_leave_balances(leave_request, balances)
        reviewed_at = timezone.now()
        for allocation in allocations:
            balance = balances_by_year[allocation.year]
            balance.used += allocation.days
            balance.save(update_fields=('used',))
            LeaveBalanceTransaction.objects.create(
                balance=balance,
                leave_request=leave_request,
                transaction_type=LeaveBalanceTransaction.TransactionType.DEDUCTION,
                days=allocation.days,
                description=f'Approved leave request {leave_request.pk}.',
                created_by=manager,
            )

        leave_request.status = LeaveRequest.Status.APPROVED
        leave_request.reviewed_by = manager
        leave_request.reviewed_at = reviewed_at
        leave_request.save(update_fields=(
            'status',
            'reviewed_by',
            'reviewed_at',
            'updated_at',
        ))
        return leave_request


def reject_leave_request(*, leave_request_id, manager, rejection_reason):
    rejection_reason = (rejection_reason or '').strip()
    if not rejection_reason:
        raise ValidationError({
            'rejection_reason': 'A rejection reason is required.',
        })

    with transaction.atomic():
        leave_request = _lock_leave_request(leave_request_id)
        if leave_request.status != LeaveRequest.Status.PENDING:
            raise WorkflowConflict()
        _require_assigned_manager(manager, leave_request.employee_id)

        leave_request.status = LeaveRequest.Status.REJECTED
        leave_request.reviewed_by = manager
        leave_request.reviewed_at = timezone.now()
        leave_request.rejection_reason = rejection_reason
        leave_request.save(update_fields=(
            'status',
            'reviewed_by',
            'reviewed_at',
            'rejection_reason',
            'updated_at',
        ))
        return leave_request


def request_leave_cancellation(*, leave_request_id, employee, reason=''):
    reason = (reason or '').strip()
    with transaction.atomic():
        leave_request = _lock_leave_request(leave_request_id)
        if leave_request.employee_id != employee.pk:
            raise PermissionDenied('Employees may only cancel their own leave.')

        if leave_request.status == LeaveRequest.Status.PENDING:
            leave_request.status = LeaveRequest.Status.CANCELLED
            leave_request.cancelled_by = employee
            leave_request.cancelled_at = timezone.now()
            leave_request.save(update_fields=(
                'status',
                'cancelled_by',
                'cancelled_at',
                'updated_at',
            ))
            return leave_request

        if leave_request.status != LeaveRequest.Status.APPROVED:
            raise WorkflowConflict()
        if not reason:
            raise ValidationError({
                'reason': 'A reason is required to request cancellation.',
            })

        policy, _ = LeavePolicy.objects.get_or_create(singleton_id=1)
        if not policy.allow_approved_cancellation:
            raise ValidationError({
                'detail': 'Approved leave cancellation is not allowed.',
            })
        if leave_request.start_date <= timezone.localdate():
            raise ValidationError({
                'detail': 'Approved leave can only be cancelled before it starts.',
            })
        if leave_request.cancellation_requests.filter(
            status=LeaveCancellationRequest.Status.PENDING,
        ).exists():
            raise WorkflowConflict('A cancellation request is already pending.')

        return LeaveCancellationRequest.objects.create(
            leave_request=leave_request,
            requested_by=employee,
            reason=reason,
        )


def approve_cancellation_request(*, cancellation_request_id, reviewer):
    with transaction.atomic():
        cancellation = get_object_or_404(
            LeaveCancellationRequest.objects.select_for_update(),
            pk=cancellation_request_id,
        )
        leave_request = _lock_leave_request(cancellation.leave_request_id)
        if cancellation.status != LeaveCancellationRequest.Status.PENDING:
            raise WorkflowConflict('This cancellation request was already reviewed.')
        if leave_request.status != LeaveRequest.Status.APPROVED:
            raise WorkflowConflict('Only approved leave can be cancelled this way.')
        _require_cancellation_reviewer(reviewer, leave_request.employee_id)

        policy, _ = LeavePolicy.objects.get_or_create(singleton_id=1)
        if (
            not policy.allow_approved_cancellation
            or leave_request.start_date <= timezone.localdate()
        ):
            raise ValidationError({
                'detail': 'Approved leave can no longer be cancelled.',
            })

        allocations, balances = _locked_year_allocations_and_balances(leave_request)
        if (
            not allocations
            or sum(allocation.days for allocation in allocations)
            != leave_request.requested_days
        ):
            raise WorkflowConflict('The yearly leave allocation is inconsistent.')
        balances_by_year = {balance.year: balance for balance in balances}
        deductions = list(
            LeaveBalanceTransaction.objects.select_for_update()
            .filter(
                leave_request=leave_request,
                transaction_type=LeaveBalanceTransaction.TransactionType.DEDUCTION,
            )
            .select_related('balance')
        )
        deductions_by_balance = {
            deduction.balance_id: deduction for deduction in deductions
        }
        if len(deductions) != len(allocations):
            raise WorkflowConflict('The original balance deductions are incomplete.')

        for allocation in allocations:
            balance = balances_by_year.get(allocation.year)
            if (
                balance is None
                or balance.employee_id != leave_request.employee_id
                or balance.leave_type_id != leave_request.leave_type_id
            ):
                raise WorkflowConflict('A matching annual leave balance is missing.')
            deduction = deductions_by_balance.get(balance.pk)
            if (
                deduction is None
                or deduction.days != allocation.days
                or balance.used < allocation.days
            ):
                raise WorkflowConflict('The original balance deduction is inconsistent.')

        reviewed_at = timezone.now()
        for allocation in allocations:
            balance = balances_by_year[allocation.year]
            balance.used -= allocation.days
            balance.save(update_fields=('used',))
            LeaveBalanceTransaction.objects.create(
                balance=balance,
                leave_request=leave_request,
                transaction_type=LeaveBalanceTransaction.TransactionType.RESTORATION,
                days=allocation.days,
                description=(
                    f'Approved cancellation request {cancellation.pk}.'
                ),
                created_by=reviewer,
            )

        cancellation.status = LeaveCancellationRequest.Status.APPROVED
        cancellation.reviewed_by = reviewer
        cancellation.reviewed_at = reviewed_at
        cancellation.save(update_fields=(
            'status',
            'reviewed_by',
            'reviewed_at',
        ))
        leave_request.status = LeaveRequest.Status.CANCELLED
        leave_request.cancelled_by = reviewer
        leave_request.cancelled_at = reviewed_at
        leave_request.save(update_fields=(
            'status',
            'cancelled_by',
            'cancelled_at',
            'updated_at',
        ))
        return cancellation


def reject_cancellation_request(
    *,
    cancellation_request_id,
    reviewer,
    rejection_reason,
):
    rejection_reason = (rejection_reason or '').strip()
    if not rejection_reason:
        raise ValidationError({
            'rejection_reason': 'A rejection reason is required.',
        })

    with transaction.atomic():
        cancellation = get_object_or_404(
            LeaveCancellationRequest.objects.select_for_update(),
            pk=cancellation_request_id,
        )
        leave_request = _lock_leave_request(cancellation.leave_request_id)
        if cancellation.status != LeaveCancellationRequest.Status.PENDING:
            raise WorkflowConflict('This cancellation request was already reviewed.')
        if leave_request.status != LeaveRequest.Status.APPROVED:
            raise WorkflowConflict('Only approved leave can be cancelled this way.')
        _require_cancellation_reviewer(reviewer, leave_request.employee_id)

        cancellation.status = LeaveCancellationRequest.Status.REJECTED
        cancellation.reviewed_by = reviewer
        cancellation.reviewed_at = timezone.now()
        cancellation.rejection_reason = rejection_reason
        cancellation.save(update_fields=(
            'status',
            'reviewed_by',
            'reviewed_at',
            'rejection_reason',
        ))
        return cancellation



def configure_leave_balance(
    *,
    employee=None,
    leave_type=None,
    year=None,
    total_allocated,
    admin,
    balance_id=None,
):
    if total_allocated < 0:
        raise ValidationError({
            'total_allocated': 'Allocated leave cannot be negative.',
        })

    with transaction.atomic():
        if balance_id is None:
            if employee is None or leave_type is None or year is None:
                raise ValidationError({
                    'detail': (
                        'Employee, leave type, and year are required '
                        'for a new balance.'
                    ),
                })

            balance, created = LeaveBalance.objects.get_or_create(
                employee=employee,
                leave_type=leave_type,
                year=year,
                defaults={'total_allocated': total_allocated},
            )

            if not created:
                raise WorkflowConflict(
                    'A balance already exists for this employee, '
                    'type, and year.'
                )

            allocation_change = total_allocated

        else:
            balance = get_object_or_404(
                LeaveBalance.objects.select_for_update(),
                pk=balance_id,
            )

            if total_allocated < balance.used:
                raise ValidationError({
                    'total_allocated': (
                        'Allocated leave cannot be less than '
                        'leave already used.'
                    ),
                })

            # Allow correcting the year when the balance has only
            # standalone allocation/de-allocation transactions.
            # Do not reassign a balance that has leave-request history.
            if year is not None and year != balance.year:
                has_leave_request_history = (
                    balance.transactions.filter(
                        leave_request__isnull=False,
                    ).exists()
                )

                if has_leave_request_history:
                    raise ValidationError({
                        'year': (
                            'Cannot change the year because this balance '
                            'has transactions linked to leave requests.'
                        ),
                    })

                duplicate_exists = LeaveBalance.objects.filter(
                    employee=balance.employee,
                    leave_type=balance.leave_type,
                    year=year,
                ).exclude(pk=balance.pk).exists()

                if duplicate_exists:
                    raise WorkflowConflict(
                        'A balance already exists for this employee, '
                        'type, and year.'
                    )

                balance.year = year

            allocation_change = (
                total_allocated - balance.total_allocated
            )

            balance.total_allocated = total_allocated

            balance.save(update_fields=(
                'year',
                'total_allocated',
            ))

        if allocation_change:
            transaction_type = (
                LeaveBalanceTransaction.TransactionType.ALLOCATION
                if allocation_change > 0
                else LeaveBalanceTransaction.TransactionType.DE_ALLOCATION
            )

            LeaveBalanceTransaction.objects.create(
                balance=balance,
                transaction_type=transaction_type,
                days=abs(allocation_change),
                description=(
                    f'Admin allocation changed by '
                    f'{allocation_change} days.'
                ),
                created_by=admin,
            )

        return balance
