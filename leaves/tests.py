from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase
from rest_framework.exceptions import ValidationError

from .admin import (
    LeaveBalanceAdmin,
    LeaveCancellationRequestAdmin,
    LeaveRequestAdmin,
    LeaveRequestYearAllocationAdmin,
    LeaveBalanceTransactionAdmin,
)
from .models import (
    Department,
    EmployeeProfile,
    LeaveBalance,
    LeaveBalanceTransaction,
    LeaveCancellationRequest,
    LeavePolicy,
    LeaveRequest,
    LeaveRequestYearAllocation,
    LeaveType,
    PublicHoliday,
)
from .permissions import (
    CanAccessLeaveRequest,
    CanCancelOwnLeave,
    CanReviewCancellationRequest,
    CanReviewLeaveRequest,
    IsManagerRole,
)
from .serializers import LeaveRequestSerializer
from .services import (
    WorkflowConflict,
    calculate_requested_days,
    calculate_year_allocations,
    reject_leave_request,
    validate_leave_balances,
    validate_no_approved_overlap,
)


class LeaveAdminConfigurationTests(SimpleTestCase):
    def test_all_leave_models_are_registered_once(self):
        models = (
            Department,
            EmployeeProfile,
            LeaveType,
            LeavePolicy,
            PublicHoliday,
            LeaveRequest,
            LeaveCancellationRequest,
            LeaveBalance,
            LeaveRequestYearAllocation,
            LeaveBalanceTransaction,
        )

        for model in models:
            with self.subTest(model=model.__name__):
                self.assertIn(model, admin.site._registry)

    def test_workflow_and_audit_records_are_read_only(self):
        request = SimpleNamespace(user=object())
        read_only_admins = (
            (LeaveRequest, LeaveRequestAdmin),
            (LeaveCancellationRequest, LeaveCancellationRequestAdmin),
            (LeaveRequestYearAllocation, LeaveRequestYearAllocationAdmin),
            (LeaveBalanceTransaction, LeaveBalanceTransactionAdmin),
        )

        for model, admin_class in read_only_admins:
            model_admin = admin_class(model, admin.site)
            with self.subTest(model=model.__name__):
                self.assertFalse(model_admin.has_add_permission(request))
                self.assertFalse(model_admin.has_change_permission(request))
                self.assertFalse(model_admin.has_delete_permission(request))

    @patch('leaves.admin.configure_leave_balance')
    def test_balance_creation_uses_audited_service(self, configure_balance):
        User = get_user_model()
        employee = User(pk=12)
        leave_type = LeaveType(pk=4, name='Annual')
        saved_balance = LeaveBalance(pk=9)
        configure_balance.return_value = saved_balance
        balance = LeaveBalance(
            employee=employee,
            leave_type=leave_type,
            year=2027,
            total_allocated=15,
        )
        request = SimpleNamespace(user=User(pk=1))
        model_admin = LeaveBalanceAdmin(LeaveBalance, admin.site)

        model_admin.save_model(request, balance, form=None, change=False)

        configure_balance.assert_called_once_with(
            employee=employee,
            leave_type=leave_type,
            year=2027,
            total_allocated=15,
            admin=request.user,
        )
        self.assertEqual(balance.pk, saved_balance.pk)


class LeavePermissionTests(SimpleTestCase):
    def make_user(self, pk, *, is_staff=False, is_superuser=False):
        return SimpleNamespace(
            pk=pk,
            is_authenticated=True,
            is_staff=is_staff,
            is_superuser=is_superuser,
        )

    def make_request(self, user):
        return SimpleNamespace(user=user)

    @patch('leaves.permissions.EmployeeProfile.objects.filter')
    def test_staff_user_is_not_a_manager(self, profile_filter):
        profile_filter.return_value.exists.return_value = False
        user = self.make_user(1, is_staff=True)

        self.assertFalse(IsManagerRole().has_permission(self.make_request(user), None))

    @patch('leaves.permissions.EmployeeProfile.objects.filter')
    def test_employee_can_access_own_leave(self, profile_filter):
        profile_filter.return_value.exists.return_value = False
        user = self.make_user(1)

        self.assertTrue(
            CanAccessLeaveRequest().has_object_permission(
                self.make_request(user),
                None,
                SimpleNamespace(employee_id=1),
            )
        )

    @patch('leaves.permissions.EmployeeProfile.objects.filter')
    def test_employee_cannot_access_another_employees_leave(self, profile_filter):
        profile_filter.return_value.exists.side_effect = [False, False]
        user = self.make_user(1)

        self.assertFalse(
            CanAccessLeaveRequest().has_object_permission(
                self.make_request(user),
                None,
                SimpleNamespace(employee_id=2),
            )
        )

    @patch('leaves.permissions.EmployeeProfile.objects.filter')
    def test_manager_can_review_assigned_team_member(self, profile_filter):
        profile_filter.return_value.exists.return_value = True
        manager = self.make_user(1)
        permission = CanReviewLeaveRequest()

        self.assertTrue(permission.has_permission(self.make_request(manager), None))
        profile_filter.reset_mock()
        self.assertTrue(
            permission.has_object_permission(
                self.make_request(manager),
                None,
                SimpleNamespace(employee_id=2),
            )
        )
        profile_filter.assert_called_once_with(
            user_id=2,
            manager__user_id=1,
        )

    @patch('leaves.permissions.EmployeeProfile.objects.filter')
    def test_manager_cannot_review_unassigned_employee(self, profile_filter):
        profile_filter.return_value.exists.return_value = False
        manager = self.make_user(1)

        self.assertFalse(
            CanReviewLeaveRequest().has_object_permission(
                self.make_request(manager),
                None,
                SimpleNamespace(employee_id=2),
            )
        )

    @patch('leaves.permissions.EmployeeProfile.objects.filter')
    def test_manager_cannot_review_own_leave(self, profile_filter):
        manager = self.make_user(1)

        self.assertFalse(
            CanReviewLeaveRequest().has_object_permission(
                self.make_request(manager),
                None,
                SimpleNamespace(employee_id=1),
            )
        )
        profile_filter.assert_not_called()

    def test_superuser_can_access_leave_as_admin(self):
        admin = self.make_user(1, is_superuser=True)

        self.assertTrue(
            CanAccessLeaveRequest().has_object_permission(
                self.make_request(admin),
                None,
                SimpleNamespace(employee_id=2),
            )
        )

    def test_only_owner_can_request_leave_cancellation(self):
        permission = CanCancelOwnLeave()
        owner = self.make_user(1)
        other_user = self.make_user(2)

        self.assertTrue(
            permission.has_object_permission(
                self.make_request(owner),
                None,
                SimpleNamespace(employee_id=1),
            )
        )
        self.assertFalse(
            permission.has_object_permission(
                self.make_request(other_user),
                None,
                SimpleNamespace(employee_id=1),
            )
        )

    @patch('leaves.permissions.EmployeeProfile.objects.filter')
    def test_manager_can_review_assigned_cancellation(self, profile_filter):
        profile_filter.return_value.exists.side_effect = [
            True,
            False,
            True,
            True,
        ]
        manager = self.make_user(1)
        permission = CanReviewCancellationRequest()
        request = self.make_request(manager)
        cancellation = SimpleNamespace(
            leave_request=SimpleNamespace(employee_id=2),
        )

        self.assertTrue(permission.has_permission(request, None))
        self.assertTrue(
            permission.has_object_permission(request, None, cancellation)
        )

    @patch('leaves.permissions.EmployeeProfile.objects.filter')
    def test_admin_can_review_cancellation(self, profile_filter):
        profile_filter.return_value.exists.return_value = False
        admin = self.make_user(1, is_superuser=True)
        permission = CanReviewCancellationRequest()
        request = self.make_request(admin)
        cancellation = SimpleNamespace(
            leave_request=SimpleNamespace(employee_id=2),
        )

        self.assertTrue(permission.has_permission(request, None))
        self.assertTrue(
            permission.has_object_permission(request, None, cancellation)
        )

    @patch('leaves.permissions.EmployeeProfile.objects.filter')
    def test_manager_cannot_review_own_cancellation(self, profile_filter):
        profile_filter.return_value.exists.return_value = True
        manager = self.make_user(1)
        permission = CanReviewCancellationRequest()
        request = self.make_request(manager)
        cancellation = SimpleNamespace(
            leave_request=SimpleNamespace(employee_id=1),
        )

        self.assertTrue(permission.has_permission(request, None))
        self.assertFalse(
            permission.has_object_permission(request, None, cancellation)
        )


class LeaveApplicationUnitTests(SimpleTestCase):
    def make_policy(
        self,
        *,
        allow_past_dates=True,
        count_weekends=True,
        count_public_holidays=True,
    ):
        return SimpleNamespace(
            allow_past_dates=allow_past_dates,
            count_weekends=count_weekends,
            count_public_holidays=count_public_holidays,
        )

    def test_calendar_day_duration_is_inclusive(self):
        days = calculate_requested_days(
            date(2026, 12, 16),
            date(2026, 12, 18),
            self.make_policy(),
        )

        self.assertEqual(days, 3)

    def test_weekend_exclusion_is_configurable(self):
        days = calculate_requested_days(
            date(2026, 12, 19),
            date(2026, 12, 21),
            self.make_policy(count_weekends=False),
        )

        self.assertEqual(days, 1)

    @patch('leaves.services.PublicHoliday.objects.filter')
    def test_public_holidays_can_be_excluded(self, holiday_filter):
        holiday_filter.return_value.values_list.return_value = [
            date(2026, 12, 17),
        ]

        days = calculate_requested_days(
            date(2026, 12, 16),
            date(2026, 12, 18),
            self.make_policy(count_public_holidays=False),
        )

        self.assertEqual(days, 2)
        holiday_filter.assert_called_once_with(
            date__range=(date(2026, 12, 16), date(2026, 12, 18)),
        )

    def test_range_without_chargeable_days_is_rejected(self):
        with self.assertRaises(ValidationError):
            calculate_requested_days(
                date(2026, 12, 19),
                date(2026, 12, 20),
                self.make_policy(count_weekends=False),
            )

    @patch('leaves.services.timezone.localdate', return_value=date(2026, 12, 16))
    def test_past_start_date_is_rejected_by_default_policy(self, localdate):
        with self.assertRaises(ValidationError):
            calculate_requested_days(
                date(2026, 12, 15),
                date(2026, 12, 17),
                self.make_policy(allow_past_dates=False),
            )

    def test_cross_year_request_is_split_into_year_allocations(self):
        allocations = calculate_year_allocations(
            date(2026, 12, 31),
            date(2027, 1, 2),
            self.make_policy(),
        )

        self.assertEqual(allocations, {2026: 1, 2027: 2})

    def test_serializer_rejects_client_owned_fields(self):
        for field in ('employee', 'status', 'requested_days', 'reviewed_by'):
            with self.subTest(field=field):
                serializer = LeaveRequestSerializer(data={field: 'forged'})
                with self.assertRaises(ValidationError):
                    serializer.is_valid(raise_exception=True)

    @patch('leaves.serializers.submit_leave_request')
    def test_serializer_uses_authenticated_user_as_owner(self, submit_request):
        employee = SimpleNamespace(pk=7)
        leave_type = SimpleNamespace(pk=2)
        validated_data = {
            'leave_type': leave_type,
            'start_date': date(2026, 12, 18),
            'end_date': date(2026, 12, 19),
            'reason': 'Personal leave',
        }
        serializer = LeaveRequestSerializer(
            context={'request': SimpleNamespace(user=employee)},
        )

        serializer.create(validated_data)

        submit_request.assert_called_once_with(
            employee=employee,
            **validated_data,
        )

    @patch('leaves.services.LeaveRequest.objects.filter')
    def test_overlap_validation_uses_approved_interval_condition(self, leave_filter):
        leave_filter.return_value.exclude.return_value.exists.return_value = True
        leave_request = SimpleNamespace(
            employee_id=4,
            start_date=date(2026, 12, 10),
            end_date=date(2026, 12, 12),
            pk=7,
        )

        with self.assertRaises(ValidationError):
            validate_no_approved_overlap(leave_request)

        leave_filter.assert_called_once_with(
            employee_id=4,
            status='A',
            start_date__lte=date(2026, 12, 12),
            end_date__gte=date(2026, 12, 10),
        )
        leave_filter.return_value.exclude.assert_called_once_with(pk=7)

    def make_balance_request(self, days=4, total_days=None):
        allocation = SimpleNamespace(year=2026, days=days)
        return SimpleNamespace(
            employee_id=1,
            leave_type_id=2,
            requested_days=days if total_days is None else total_days,
            year_allocations=SimpleNamespace(all=lambda: [allocation]),
        )

    def make_balance(self, available):
        return SimpleNamespace(
            year=2026,
            employee_id=1,
            leave_type_id=2,
            available=available,
        )

    def test_balance_validation_accepts_sufficient_balance(self):
        balance = self.make_balance(available=4)

        result = validate_leave_balances(
            self.make_balance_request(),
            [balance],
        )

        self.assertEqual(result, {2026: balance})

    def test_balance_validation_rejects_missing_annual_balance(self):
        with self.assertRaises(ValidationError):
            validate_leave_balances(self.make_balance_request(), [])

    def test_balance_validation_rejects_inconsistent_year_allocation(self):
        with self.assertRaises(ValidationError):
            validate_leave_balances(
                self.make_balance_request(total_days=5),
                [self.make_balance(available=5)],
            )

    def test_balance_validation_rejects_insufficient_balance(self):
        with self.assertRaises(ValidationError):
            validate_leave_balances(
                self.make_balance_request(),
                [self.make_balance(available=3)],
            )

    def test_rejection_requires_a_reason(self):
        with self.assertRaises(ValidationError):
            reject_leave_request(
                leave_request_id=7,
                manager=SimpleNamespace(pk=1),
                rejection_reason='  ',
            )

    def test_processed_workflow_conflict_uses_http_409(self):
        self.assertEqual(WorkflowConflict.status_code, 409)
