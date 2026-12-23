from rest_framework import mixins, status, viewsets
from rest_framework.generics import RetrieveUpdateAPIView
from rest_framework.response import Response

from .admin_serializers import (
    AdminLeaveRequestSerializer,
    DepartmentAdminSerializer,
    EmployeeCreateSerializer,
    EmployeeProfileAdminSerializer,
    LeaveBalanceAdminSerializer,
    LeaveBalanceAllocationSerializer,
    LeaveBalanceTransactionAdminSerializer,
    LeaveBalanceWriteSerializer,
    LeavePolicyAdminSerializer,
    LeaveTypeAdminSerializer,
    PublicHolidayAdminSerializer,
)
from .models import (
    Department,
    EmployeeProfile,
    LeaveBalance,
    LeaveBalanceTransaction,
    LeavePolicy,
    LeaveRequest,
    LeaveType,
    PublicHoliday,
)
from .permissions import IsAdminRole
from .services import configure_leave_balance


class EmployeeProfileAdminViewSet(
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    permission_classes = (IsAdminRole,)

    def get_queryset(self):
        return EmployeeProfile.objects.select_related(
            'user',
            'department',
            'manager',
            'manager__user',
        )

    def get_serializer_class(self):
        if self.action == 'create':
            return EmployeeCreateSerializer
        return EmployeeProfileAdminSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile = serializer.save()
        response_serializer = EmployeeProfileAdminSerializer(
            profile,
            context=self.get_serializer_context(),
        )
        return Response(
            response_serializer.data,
            status=status.HTTP_201_CREATED,
        )


class DepartmentAdminViewSet(
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    queryset = Department.objects.all().order_by('name')
    serializer_class = DepartmentAdminSerializer
    permission_classes = (IsAdminRole,)


class LeaveTypeAdminViewSet(
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    queryset = LeaveType.objects.all().order_by('name')
    serializer_class = LeaveTypeAdminSerializer
    permission_classes = (IsAdminRole,)


class PublicHolidayAdminViewSet(
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    queryset = PublicHoliday.objects.all().order_by('date')
    serializer_class = PublicHolidayAdminSerializer
    permission_classes = (IsAdminRole,)


class LeavePolicyAdminView(RetrieveUpdateAPIView):
    serializer_class = LeavePolicyAdminSerializer
    permission_classes = (IsAdminRole,)

    def get_object(self):
        policy, _ = LeavePolicy.objects.get_or_create(singleton_id=1)
        return policy


class AdminLeaveRequestViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = AdminLeaveRequestSerializer
    permission_classes = (IsAdminRole,)

    def get_queryset(self):
        return LeaveRequest.objects.select_related(
            'employee',
            'leave_type',
            'reviewed_by',
            'cancelled_by',
        ).order_by('-created_at')


class LeaveBalanceAdminViewSet(
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    permission_classes = (IsAdminRole,)

    def get_queryset(self):
        return LeaveBalance.objects.select_related(
            'employee',
            'leave_type',
        ).order_by('employee_id', 'year')

    def get_serializer_class(self):
        if self.action == 'create':
            return LeaveBalanceWriteSerializer
        if self.action in ('update', 'partial_update'):
            return LeaveBalanceAllocationSerializer
        return LeaveBalanceAdminSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        balance = configure_leave_balance(
            **serializer.validated_data,
            admin=request.user,
        )
        return Response(
            LeaveBalanceAdminSerializer(
                balance,
                context=self.get_serializer_context(),
            ).data,
            status=status.HTTP_201_CREATED,
        )

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop('partial', False)
        balance = self.get_object()
        serializer = self.get_serializer(
            balance,
            data=request.data,
            partial=partial,
        )
        serializer.is_valid(raise_exception=True)
        updated = configure_leave_balance(
            balance_id=balance.pk,
            total_allocated=serializer.validated_data['total_allocated'],
            admin=request.user,
        )
        return Response(
            LeaveBalanceAdminSerializer(
                updated,
                context=self.get_serializer_context(),
            ).data,
        )


class LeaveBalanceTransactionAdminViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = LeaveBalanceTransaction.objects.select_related(
        'balance',
        'leave_request',
        'created_by',
    ).order_by('-created_at')
    serializer_class = LeaveBalanceTransactionAdminSerializer
    permission_classes = (IsAdminRole,)
