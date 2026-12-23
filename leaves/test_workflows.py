from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.test import APIClient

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
)
from .services import (
    WorkflowConflict,
    approve_cancellation_request,
    approve_leave_request,
    reject_cancellation_request,
    reject_leave_request,
    request_leave_cancellation,
)


User = get_user_model()


class LeaveWorkflowDatabaseTests(TestCase):
    def setUp(self):
        self.department = Department.objects.create(name='Operations')
        self.manager = User.objects.create_user(
            username='manager',
            password='not-used-in-tests',
        )
        self.manager_profile = EmployeeProfile.objects.create(
            user=self.manager,
            employee_id='M-001',
            role=EmployeeProfile.Role.MANAGER,
            department=self.department,
        )
        self.employee = User.objects.create_user(
            username='employee',
            password='not-used-in-tests',
        )
        self.employee_profile = EmployeeProfile.objects.create(
            user=self.employee,
            employee_id='E-001',
            department=self.department,
            manager=self.manager_profile,
        )
        self.other_manager = User.objects.create_user(
            username='other-manager',
            password='not-used-in-tests',
        )
        self.other_manager_profile = EmployeeProfile.objects.create(
            user=self.other_manager,
            employee_id='M-002',
            role=EmployeeProfile.Role.MANAGER,
            department=self.department,
        )
        self.other_employee = User.objects.create_user(
            username='other-employee',
            password='not-used-in-tests',
        )
        EmployeeProfile.objects.create(
            user=self.other_employee,
            employee_id='E-002',
            department=self.department,
            manager=self.other_manager_profile,
        )
        self.leave_type = LeaveType.objects.create(name='Annual')
        LeavePolicy.objects.create(singleton_id=1)

    def create_balance(self, year, total=20, used=0, employee=None):
        return LeaveBalance.objects.create(
            employee=employee or self.employee,
            leave_type=self.leave_type,
            year=year,
            total_allocated=total,
            used=used,
        )

    def create_leave(
        self,
        *,
        employee=None,
        start_date=date(2027, 1, 5),
        end_date=date(2027, 1, 6),
        allocations=None,
        status=LeaveRequest.Status.PENDING,
        reviewed_by=None,
    ):
        allocations = allocations or {start_date.year: 2}
        leave_request = LeaveRequest.objects.create(
            employee=employee or self.employee,
            leave_type=self.leave_type,
            start_date=start_date,
            end_date=end_date,
            requested_days=sum(allocations.values()),
            reason='Personal leave',
            status=status,
            reviewed_by=reviewed_by,
            reviewed_at=timezone.now() if reviewed_by else None,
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

    def test_approval_deducts_once_and_records_transaction(self):
        balance = self.create_balance(2027)
        leave_request = self.create_leave()

        approved = approve_leave_request(
            leave_request_id=leave_request.pk,
            manager=self.manager,
        )

        balance.refresh_from_db()
        self.assertEqual(approved.status, LeaveRequest.Status.APPROVED)
        self.assertEqual(approved.reviewed_by, self.manager)
        self.assertEqual(balance.used, 2)
        self.assertEqual(
            LeaveBalanceTransaction.objects.filter(
                leave_request=leave_request,
                transaction_type=LeaveBalanceTransaction.TransactionType.DEDUCTION,
            ).count(),
            1,
        )

        with self.assertRaises(WorkflowConflict):
            approve_leave_request(
                leave_request_id=leave_request.pk,
                manager=self.manager,
            )

        balance.refresh_from_db()
        self.assertEqual(balance.used, 2)

    def test_rejection_requires_reason_and_does_not_deduct(self):
        balance = self.create_balance(2027)
        leave_request = self.create_leave()

        with self.assertRaises(ValidationError):
            reject_leave_request(
                leave_request_id=leave_request.pk,
                manager=self.manager,
                rejection_reason='  ',
            )

        rejected = reject_leave_request(
            leave_request_id=leave_request.pk,
            manager=self.manager,
            rejection_reason='Insufficient notice.',
        )

        balance.refresh_from_db()
        self.assertEqual(rejected.status, LeaveRequest.Status.REJECTED)
        self.assertEqual(rejected.rejection_reason, 'Insufficient notice.')
        self.assertEqual(balance.used, 0)
        self.assertFalse(
            LeaveBalanceTransaction.objects.filter(
                leave_request=leave_request,
            ).exists()
        )

    def test_approved_overlap_prevents_approval_without_partial_changes(self):
        balance = self.create_balance(2027)
        existing = self.create_leave(
            start_date=date(2027, 1, 5),
            end_date=date(2027, 1, 7),
            allocations={2027: 3},
        )
        approve_leave_request(
            leave_request_id=existing.pk,
            manager=self.manager,
        )
        overlapping = self.create_leave(
            start_date=date(2027, 1, 7),
            end_date=date(2027, 1, 8),
            allocations={2027: 2},
        )

        with self.assertRaises(ValidationError):
            approve_leave_request(
                leave_request_id=overlapping.pk,
                manager=self.manager,
            )

        overlapping.refresh_from_db()
        balance.refresh_from_db()
        self.assertEqual(overlapping.status, LeaveRequest.Status.PENDING)
        self.assertEqual(balance.used, 3)
        self.assertFalse(
            LeaveBalanceTransaction.objects.filter(
                leave_request=overlapping,
            ).exists()
        )

    def test_insufficient_balance_prevents_approval_without_partial_changes(self):
        balance = self.create_balance(2027, total=1)
        leave_request = self.create_leave()

        with self.assertRaises(ValidationError):
            approve_leave_request(
                leave_request_id=leave_request.pk,
                manager=self.manager,
            )

        leave_request.refresh_from_db()
        balance.refresh_from_db()
        self.assertEqual(leave_request.status, LeaveRequest.Status.PENDING)
        self.assertEqual(balance.used, 0)
        self.assertFalse(
            LeaveBalanceTransaction.objects.filter(
                leave_request=leave_request,
            ).exists()
        )

    def test_manager_cannot_review_unassigned_or_own_request(self):
        request_for_other_team = self.create_leave(employee=self.other_employee)
        with self.assertRaises(PermissionDenied):
            approve_leave_request(
                leave_request_id=request_for_other_team.pk,
                manager=self.manager,
            )

        manager_leave = self.create_leave(employee=self.manager)
        with self.assertRaises(PermissionDenied):
            approve_leave_request(
                leave_request_id=manager_leave.pk,
                manager=self.manager,
            )

        request_for_other_team.refresh_from_db()
        manager_leave.refresh_from_db()
        self.assertEqual(request_for_other_team.status, LeaveRequest.Status.PENDING)
        self.assertEqual(manager_leave.status, LeaveRequest.Status.PENDING)

    def test_pending_leave_cancellation_does_not_touch_balance(self):
        leave_request = self.create_leave()

        cancelled = request_leave_cancellation(
            leave_request_id=leave_request.pk,
            employee=self.employee,
        )

        self.assertEqual(cancelled.status, LeaveRequest.Status.CANCELLED)
        self.assertEqual(cancelled.cancelled_by, self.employee)
        self.assertIsNotNone(cancelled.cancelled_at)
        self.assertFalse(
            LeaveBalanceTransaction.objects.filter(
                leave_request=leave_request,
            ).exists()
        )

    def test_approved_leave_cancellation_restores_each_year_once(self):
        balance_2026 = self.create_balance(2026, total=20)
        balance_2027 = self.create_balance(2027, total=20)
        leave_request = self.create_leave(
            start_date=date(2026, 12, 31),
            end_date=date(2027, 1, 2),
            allocations={2026: 1, 2027: 2},
        )
        approve_leave_request(
            leave_request_id=leave_request.pk,
            manager=self.manager,
        )
        cancellation = request_leave_cancellation(
            leave_request_id=leave_request.pk,
            employee=self.employee,
            reason='Plans changed.',
        )

        leave_request.refresh_from_db()
        balance_2026.refresh_from_db()
        balance_2027.refresh_from_db()
        self.assertIsInstance(cancellation, LeaveCancellationRequest)
        self.assertEqual(leave_request.status, LeaveRequest.Status.APPROVED)
        self.assertEqual(cancellation.status, LeaveCancellationRequest.Status.PENDING)
        self.assertEqual((balance_2026.used, balance_2027.used), (1, 2))

        approved_cancellation = approve_cancellation_request(
            cancellation_request_id=cancellation.pk,
            reviewer=self.manager,
        )
        leave_request.refresh_from_db()
        balance_2026.refresh_from_db()
        balance_2027.refresh_from_db()
        self.assertEqual(
            approved_cancellation.status,
            LeaveCancellationRequest.Status.APPROVED,
        )
        self.assertEqual(leave_request.status, LeaveRequest.Status.CANCELLED)
        self.assertEqual((balance_2026.used, balance_2027.used), (0, 0))
        self.assertEqual(
            LeaveBalanceTransaction.objects.filter(
                leave_request=leave_request,
                transaction_type=LeaveBalanceTransaction.TransactionType.RESTORATION,
            ).count(),
            2,
        )

        with self.assertRaises(WorkflowConflict):
            approve_cancellation_request(
                cancellation_request_id=cancellation.pk,
                reviewer=self.manager,
            )
        balance_2026.refresh_from_db()
        balance_2027.refresh_from_db()
        self.assertEqual((balance_2026.used, balance_2027.used), (0, 0))

    def test_rejected_cancellation_keeps_approved_leave_and_balance(self):
        balance = self.create_balance(2027)
        leave_request = self.create_leave()
        approve_leave_request(
            leave_request_id=leave_request.pk,
            manager=self.manager,
        )
        cancellation = request_leave_cancellation(
            leave_request_id=leave_request.pk,
            employee=self.employee,
            reason='Plans changed.',
        )

        rejected = reject_cancellation_request(
            cancellation_request_id=cancellation.pk,
            reviewer=self.manager,
            rejection_reason='Too close to the leave start date.',
        )

        leave_request.refresh_from_db()
        balance.refresh_from_db()
        self.assertEqual(rejected.status, LeaveCancellationRequest.Status.REJECTED)
        self.assertEqual(leave_request.status, LeaveRequest.Status.APPROVED)
        self.assertEqual(balance.used, 2)
        self.assertEqual(
            LeaveBalanceTransaction.objects.filter(
                leave_request=leave_request,
                transaction_type=LeaveBalanceTransaction.TransactionType.RESTORATION,
            ).count(),
            0,
        )


class LeaveApiDatabaseTests(TestCase):
    def setUp(self):
        self.department = Department.objects.create(name='Operations')
        self.manager = User.objects.create_user(
            username='manager-api',
            password='test-password',
        )
        manager_profile = EmployeeProfile.objects.create(
            user=self.manager,
            employee_id='M-API',
            role=EmployeeProfile.Role.MANAGER,
            department=self.department,
        )
        self.employee = User.objects.create_user(
            username='employee-api',
            password='test-password',
        )
        EmployeeProfile.objects.create(
            user=self.employee,
            employee_id='E-API',
            department=self.department,
            manager=manager_profile,
        )
        self.leave_type = LeaveType.objects.create(name='Annual')
        LeavePolicy.objects.create(singleton_id=1)
        self.client = APIClient()

    def create_leave(self, employee, start_date=date(2027, 1, 5)):
        leave_request = LeaveRequest.objects.create(
            employee=employee,
            leave_type=self.leave_type,
            start_date=start_date,
            end_date=start_date,
            requested_days=1,
            reason='Annual leave',
        )
        LeaveRequestYearAllocation.objects.create(
            leave_request=leave_request,
            year=start_date.year,
            days=1,
        )
        return leave_request

    def test_employee_list_is_limited_to_own_requests(self):
        own_request = self.create_leave(self.employee)
        another_user = User.objects.create_user(
            username='another-api',
            password='test-password',
        )
        self.create_leave(another_user)
        self.client.force_authenticate(self.employee)

        response = self.client.get('/api/leaves/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item['id'] for item in response.data['results']],
            [own_request.pk],
        )
        self.assertNotIn('employee_name', response.data['results'][0])
        self.assertNotIn('employee_username', response.data['results'][0])

    def test_manager_leave_list_and_rejection_include_employee_identity(self):
        leave_request = self.create_leave(self.employee)
        self.employee.first_name = 'Avery'
        self.employee.last_name = 'Ng'
        self.employee.save(update_fields=('first_name', 'last_name'))
        self.client.force_authenticate(self.manager)

        list_response = self.client.get('/api/manager/leaves/')

        self.assertEqual(list_response.status_code, 200)
        leave_data = list_response.data['results'][0]
        self.assertEqual(leave_data['id'], leave_request.pk)
        self.assertEqual(leave_data['employee_name'], 'Avery Ng')
        self.assertEqual(leave_data['employee_username'], self.employee.username)

        reject_response = self.client.post(
            f'/api/manager/leaves/{leave_request.pk}/reject/',
            {'rejection_reason': 'Coverage is unavailable.'},
            format='json',
        )

        self.assertEqual(reject_response.status_code, 200)
        self.assertEqual(reject_response.data['employee_name'], 'Avery Ng')
        self.assertEqual(
            reject_response.data['employee_username'],
            self.employee.username,
        )

    def test_authenticated_employee_can_list_only_active_leave_types(self):
        inactive_type = LeaveType.objects.create(
            name='Inactive leave',
            is_active=False,
        )
        self.client.force_authenticate(self.employee)

        response = self.client.get('/api/leave-types/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data['results'],
            [{'id': self.leave_type.pk, 'name': self.leave_type.name}],
        )
        self.assertNotIn(
            inactive_type.pk,
            [item['id'] for item in response.data['results']],
        )

    def test_leave_type_catalog_requires_authentication(self):
        response = self.client.get('/api/leave-types/')

        self.assertEqual(response.status_code, 401)

    def test_employee_cannot_update_leave_directly(self):
        leave_request = self.create_leave(self.employee)
        self.client.force_authenticate(self.employee)

        response = self.client.patch(
            f'/api/leaves/{leave_request.pk}/',
            {'reason': 'Changed'},
            format='json',
        )

        self.assertEqual(response.status_code, 405)

    def test_leave_creation_ignores_no_owner_payload_and_uses_auth_user(self):
        self.client.force_authenticate(self.employee)

        response = self.client.post(
            '/api/leaves/',
            {
                'leave_type': self.leave_type.pk,
                'start_date': '2027-01-05',
                'end_date': '2027-01-06',
                'reason': 'Family event',
                'employee': self.manager.pk,
            },
            format='json',
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn('employee', response.data)
        self.assertFalse(LeaveRequest.objects.exists())


class AdminApiDatabaseTests(TestCase):
    def setUp(self):
        self.department = Department.objects.create(name='Administration')
        self.admin = User.objects.create_superuser(
            username='admin-api',
            email='admin@example.test',
            password='Admin-Test-Password-2027!',
        )
        self.manager = User.objects.create_user(
            username='manager-admin-api',
            password='test-password',
        )
        manager_profile = EmployeeProfile.objects.create(
            user=self.manager,
            employee_id='M-ADMIN-API',
            role=EmployeeProfile.Role.MANAGER,
            department=self.department,
        )
        self.employee = User.objects.create_user(
            username='employee-admin-api',
            email='employee@example.test',
            password='test-password',
        )
        self.employee_profile = EmployeeProfile.objects.create(
            user=self.employee,
            employee_id='E-ADMIN-API',
            department=self.department,
            manager=manager_profile,
        )
        self.leave_type = LeaveType.objects.create(name='Annual')
        LeavePolicy.objects.create(singleton_id=1)
        self.client = APIClient()

    def test_staff_user_without_admin_role_cannot_use_admin_api(self):
        self.employee.is_staff = True
        self.employee.save(update_fields=('is_staff',))
        self.client.force_authenticate(self.employee)

        response = self.client.get('/api/admin/employees/')

        self.assertEqual(response.status_code, 403)

    def test_admin_can_create_account_without_exposing_password(self):
        self.client.force_authenticate(self.admin)

        response = self.client.post(
            '/api/admin/employees/',
            {
                'username': 'new-employee',
                'password': 'Valid-Long-Password-2027!',
                'email': 'new.employee@example.test',
                'employee_id': 'E-NEW-001',
                'role': EmployeeProfile.Role.EMPLOYEE,
                'department': self.department.pk,
                'manager': self.employee_profile.manager_id,
            },
            format='json',
        )

        self.assertEqual(response.status_code, 201)
        self.assertNotIn('password', response.data)
        created_user = User.objects.get(username='new-employee')
        self.assertTrue(created_user.check_password('Valid-Long-Password-2027!'))
        self.assertEqual(
            created_user.employee_profile.manager_id,
            self.employee_profile.manager_id,
        )

    def test_employee_me_and_balance_endpoints_are_user_scoped(self):
        LeaveBalance.objects.create(
            employee=self.employee,
            leave_type=self.leave_type,
            year=2027,
            total_allocated=20,
            used=3,
        )
        other_user = User.objects.create_user(
            username='other-balance-user',
            password='test-password',
        )
        other_profile = EmployeeProfile.objects.create(
            user=other_user,
            employee_id='E-OTHER-BAL',
        )
        LeaveBalance.objects.create(
            employee=other_user,
            leave_type=self.leave_type,
            year=2027,
            total_allocated=10,
            used=0,
        )
        self.client.force_authenticate(self.employee)

        profile_response = self.client.get('/api/employees/me/')
        balance_response = self.client.get('/api/employees/me/balance/')

        self.assertEqual(profile_response.status_code, 200)
        self.assertEqual(profile_response.data['employee_id'], 'E-ADMIN-API')
        self.assertEqual(balance_response.status_code, 200)
        self.assertEqual(len(balance_response.data['results']), 1)
        self.assertEqual(
            balance_response.data['results'][0]['available'],
            17,
        )
        self.assertNotEqual(
            balance_response.data['results'][0]['employee'],
            other_profile.user_id,
        )

    def test_balance_allocations_are_audited_and_cannot_drop_below_used(self):
        self.client.force_authenticate(self.admin)
        response = self.client.post(
            '/api/admin/balances/',
            {
                'employee': self.employee.pk,
                'leave_type': self.leave_type.pk,
                'year': 2027,
                'total_allocated': 20,
            },
            format='json',
        )

        self.assertEqual(response.status_code, 201)
        balance_id = response.data['id']
        self.assertTrue(
            LeaveBalanceTransaction.objects.filter(
                balance_id=balance_id,
                transaction_type=LeaveBalanceTransaction.TransactionType.ALLOCATION,
                days=20,
                created_by=self.admin,
            ).exists()
        )

        update_response = self.client.patch(
            f'/api/admin/balances/{balance_id}/',
            {'total_allocated': 16},
            format='json',
        )
        self.assertEqual(update_response.status_code, 200)
        self.assertTrue(
            LeaveBalanceTransaction.objects.filter(
                balance_id=balance_id,
                transaction_type=LeaveBalanceTransaction.TransactionType.DE_ALLOCATION,
                days=4,
                created_by=self.admin,
            ).exists()
        )

        duplicate_response = self.client.post(
            '/api/admin/balances/',
            {
                'employee': self.employee.pk,
                'leave_type': self.leave_type.pk,
                'year': 2027,
                'total_allocated': 20,
            },
            format='json',
        )
        self.assertEqual(duplicate_response.status_code, 409)

        balance = LeaveBalance.objects.get(pk=balance_id)
        balance.used = 5
        balance.save(update_fields=('used',))
        reduce_below_used = self.client.patch(
            f'/api/admin/balances/{balance_id}/',
            {'total_allocated': 4},
            format='json',
        )
        balance.refresh_from_db()
        self.assertEqual(reduce_below_used.status_code, 400)
        self.assertEqual(balance.total_allocated, 16)

    def test_balance_transactions_are_read_only(self):
        balance = LeaveBalance.objects.create(
            employee=self.employee,
            leave_type=self.leave_type,
            year=2027,
            total_allocated=5,
        )
        transaction_record = LeaveBalanceTransaction.objects.create(
            balance=balance,
            transaction_type=LeaveBalanceTransaction.TransactionType.ALLOCATION,
            days=5,
            description='Initial allocation',
            created_by=self.admin,
        )
        self.client.force_authenticate(self.admin)

        response = self.client.patch(
            f'/api/admin/transactions/{transaction_record.pk}/',
            {'days': 100},
            format='json',
        )

        transaction_record.refresh_from_db()
        self.assertEqual(response.status_code, 405)
        self.assertEqual(transaction_record.days, 5)
