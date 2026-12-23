from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q


class Department(models.Model):
    name = models.CharField(max_length=100, unique=True)

    def __str__(self):
        return self.name


class EmployeeProfile(models.Model):
    class Role(models.TextChoices):
        EMPLOYEE = 'employee', 'Employee'
        MANAGER = 'manager', 'Manager'
        ADMIN = 'admin', 'Admin'

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='employee_profile',
    )
    employee_id = models.CharField(max_length=50, unique=True)
    role = models.CharField(
        max_length=10,
        choices=Role.choices,
        default=Role.EMPLOYEE,
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='employees',
    )
    manager = models.ForeignKey(
        'self',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='team_members',
    )

    def __str__(self):
        return f'{self.employee_id} ({self.user.get_username()})'


class LeaveType(models.Model):
    name = models.CharField(max_length=100, unique=True)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return self.name


class LeavePolicy(models.Model):
    singleton_id = models.PositiveSmallIntegerField(
        primary_key=True,
        default=1,
        editable=False,
    )
    count_weekends = models.BooleanField(default=True)
    count_public_holidays = models.BooleanField(default=True)
    allow_past_dates = models.BooleanField(default=False)
    allow_approved_cancellation = models.BooleanField(default=True)

    def __str__(self):
        return 'Default leave policy'


class PublicHoliday(models.Model):
    date = models.DateField(unique=True)
    name = models.CharField(max_length=150)

    def __str__(self):
        return f'{self.name} ({self.date})'


class LeaveRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = 'P', 'Pending'
        APPROVED = 'A', 'Approved'
        REJECTED = 'R', 'Rejected'
        CANCELLED = 'C', 'Cancelled'

    employee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='leave_requests',
    )
    leave_type = models.ForeignKey(
        LeaveType,
        on_delete=models.PROTECT,
        related_name='leave_requests',
    )
    start_date = models.DateField()
    end_date = models.DateField()
    requested_days = models.PositiveIntegerField(
        validators=[MinValueValidator(1)],
    )
    reason = models.CharField(max_length=300)
    status = models.CharField(
        max_length=1,
        choices=Status.choices,
        default=Status.PENDING,
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_leave_requests',
    )
    rejection_reason = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='cancelled_leave_requests',
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ('-created_at',)
        constraints = [
            models.CheckConstraint(
                condition=Q(start_date__lte=F('end_date')),
                name='leave_dates_ordered',
            ),
            models.CheckConstraint(
                condition=Q(requested_days__gt=0),
                name='leave_days_positive',
            ),
            models.CheckConstraint(
                condition=~Q(status='R')
                | Q(rejection_reason__gt=''),
                name='rejected_leave_has_reason',
            ),
            models.CheckConstraint(
                condition=~Q(status__in=('A', 'R'))
                | (
                    Q(reviewed_by__isnull=False)
                    & ~Q(reviewed_by=F('employee'))
                    & Q(reviewed_at__isnull=False)
                ),
                name='leave_decision_reviewer_valid',
            ),
            models.CheckConstraint(
                condition=~Q(status='C')
                | (
                    Q(cancelled_by__isnull=False)
                    & Q(cancelled_at__isnull=False)
                ),
                name='cancelled_leave_has_actor_time',
            ),
        ]

    def __str__(self):
        return f'{self.employee} - {self.start_date} to {self.end_date}'


class LeaveCancellationRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = 'P', 'Pending'
        APPROVED = 'A', 'Approved'
        REJECTED = 'R', 'Rejected'

    leave_request = models.ForeignKey(
        LeaveRequest,
        on_delete=models.CASCADE,
        related_name='cancellation_requests',
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='leave_cancellation_requests',
    )
    reason = models.TextField()
    status = models.CharField(
        max_length=1,
        choices=Status.choices,
        default=Status.PENDING,
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_cancellation_requests',
    )
    rejection_reason = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ('-created_at',)
        constraints = [
            models.CheckConstraint(
                condition=Q(reason__gt=''),
                name='cancellation_reason_required',
            ),
            models.CheckConstraint(
                condition=~Q(status='R') | Q(rejection_reason__gt=''),
                name='rejected_cancellation_has_reason',
            ),
            models.CheckConstraint(
                condition=~Q(status__in=('A', 'R'))
                | (
                    Q(reviewed_by__isnull=False)
                    & Q(reviewed_at__isnull=False)
                ),
                name='cancellation_review_has_reviewer',
            ),
        ]

    def __str__(self):
        return f'Cancellation for leave request {self.leave_request_id}'


class LeaveBalance(models.Model):
    employee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='leave_balances',
    )
    leave_type = models.ForeignKey(
        LeaveType,
        on_delete=models.PROTECT,
        related_name='balances',
    )
    year = models.PositiveSmallIntegerField()
    total_allocated = models.PositiveIntegerField(
        validators=[MinValueValidator(0)],
    )
    used = models.PositiveIntegerField(
        default=0,
        validators=[MinValueValidator(0)],
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=('employee', 'leave_type', 'year'),
                name='unique_employee_leave_balance_year',
            ),
            models.CheckConstraint(
                condition=Q(used__lte=F('total_allocated')),
                name='leave_balance_used_within_allocation',
            ),
        ]

    @property
    def available(self):

        total = self.total_allocated or 0
        used = self.used or 0
        return total - used

    def __str__(self):
        return f'{self.employee} - {self.leave_type} ({self.year})'


class LeaveRequestYearAllocation(models.Model):
    leave_request = models.ForeignKey(
        LeaveRequest,
        on_delete=models.CASCADE,
        related_name='year_allocations',
    )
    year = models.PositiveSmallIntegerField()
    days = models.PositiveIntegerField(
        validators=[MinValueValidator(1)],
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=('leave_request', 'year'),
                name='unique_leave_request_year_allocation',
            ),
            models.CheckConstraint(
                condition=Q(days__gt=0),
                name='leave_year_allocation_days_positive',
            ),
        ]

    def __str__(self):
        return f'{self.leave_request_id} - {self.year}: {self.days} days'


class LeaveBalanceTransaction(models.Model):
    class TransactionType(models.TextChoices):
        DEDUCTION = 'D', 'Deduction'
        RESTORATION = 'R', 'Restoration'
        ALLOCATION = 'L', 'Allocation'
        DE_ALLOCATION = 'U', 'De-allocation'

    balance = models.ForeignKey(
        LeaveBalance,
        on_delete=models.PROTECT,
        related_name='transactions',
    )
    leave_request = models.ForeignKey(
        LeaveRequest,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='balance_transactions',
    )
    transaction_type = models.CharField(
        max_length=1,
        choices=TransactionType.choices,
    )
    days = models.PositiveIntegerField(
        validators=[MinValueValidator(1)],
    )
    description = models.CharField(max_length=300)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_balance_transactions',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('created_at',)
        constraints = [
            models.UniqueConstraint(
                fields=('leave_request', 'balance', 'transaction_type'),
                name='unique_leave_request_balance_transaction_type',
            ),
            models.CheckConstraint(
                condition=Q(days__gt=0),
                name='balance_transaction_days_positive',
            ),
        ]

    def __str__(self):
        return f'{self.get_transaction_type_display()}: {self.days} days'
