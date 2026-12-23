from django.urls import include, path
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from .admin_views import (
    AdminLeaveRequestViewSet,
    DepartmentAdminViewSet,
    EmployeeProfileAdminViewSet,
    LeaveBalanceAdminViewSet,
    LeaveBalanceTransactionAdminViewSet,
    LeavePolicyAdminView,
    LeaveTypeAdminViewSet,
    PublicHolidayAdminViewSet,
)
from .employee_views import (
    ActiveLeaveTypeListView,
    EmployeeBalanceListView,
    EmployeeMeView,
)
from .views import (
    LeaveRequestViewSet,
    ManagerCancellationRequestViewSet,
    ManagerLeaveRequestViewSet,
)


router = DefaultRouter()
router.register('leaves', LeaveRequestViewSet, basename='leave-request')
router.register(
    'manager/leaves',
    ManagerLeaveRequestViewSet,
    basename='manager-leave-request',
)
router.register(
    'manager/cancellations',
    ManagerCancellationRequestViewSet,
    basename='manager-leave-cancellation',
)
router.register(
    'admin/employees',
    EmployeeProfileAdminViewSet,
    basename='admin-employee',
)
router.register(
    'admin/departments',
    DepartmentAdminViewSet,
    basename='admin-department',
)
router.register(
    'admin/leave-types',
    LeaveTypeAdminViewSet,
    basename='admin-leave-type',
)
router.register(
    'admin/holidays',
    PublicHolidayAdminViewSet,
    basename='admin-public-holiday',
)
router.register(
    'admin/balances',
    LeaveBalanceAdminViewSet,
    basename='admin-leave-balance',
)
router.register(
    'admin/transactions',
    LeaveBalanceTransactionAdminViewSet,
    basename='admin-leave-balance-transaction',
)
router.register(
    'admin/leaves',
    AdminLeaveRequestViewSet,
    basename='admin-leave-request',
)

urlpatterns = [
    path('auth/token/', TokenObtainPairView.as_view(), name='token_obtain_pair'),
    path('auth/refresh/', TokenRefreshView.as_view(), name='token_refresh'),
    path('employees/me/', EmployeeMeView.as_view(), name='employee-me'),
    path(
        'leave-types/',
        ActiveLeaveTypeListView.as_view(),
        name='leave-type-list',
    ),
    path(
        'employees/me/balance/',
        EmployeeBalanceListView.as_view(),
        name='employee-balance',
    ),
    path('admin/policy/', LeavePolicyAdminView.as_view(), name='admin-policy'),
    path('', include(router.urls)),
]
