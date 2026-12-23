from django.shortcuts import get_object_or_404
from rest_framework.generics import ListAPIView, RetrieveAPIView
from rest_framework.permissions import IsAuthenticated

from .serializers import LeaveTypeListSerializer
from .admin_serializers import (
    EmployeeProfileAdminSerializer,
    LeaveBalanceAdminSerializer,
)
from .models import EmployeeProfile, LeaveBalance, LeaveType


class ActiveLeaveTypeListView(ListAPIView):
    serializer_class = LeaveTypeListSerializer
    permission_classes = (IsAuthenticated,)
    queryset = LeaveType.objects.filter(is_active=True).order_by('name')


class EmployeeMeView(RetrieveAPIView):
    serializer_class = EmployeeProfileAdminSerializer
    permission_classes = (IsAuthenticated,)

    def get_object(self):
        return get_object_or_404(
            EmployeeProfile.objects.select_related(
                'user',
                'department',
                'manager',
                'manager__user',
            ),
            user=self.request.user,
        )


class EmployeeBalanceListView(ListAPIView):
    serializer_class = LeaveBalanceAdminSerializer
    permission_classes = (IsAuthenticated,)

    def get_queryset(self):
        return LeaveBalance.objects.filter(
            employee=self.request.user,
        ).select_related('employee', 'leave_type').order_by('year', 'leave_type_id')
