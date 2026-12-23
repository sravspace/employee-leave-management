from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from .models import LeaveCancellationRequest, LeaveRequest
from .permissions import (
    CanAccessLeaveRequest,
    CanCancelOwnLeave,
    CanReviewCancellationRequest,
    CanReviewLeaveRequest,
    CanSubmitLeave,
    IsManagerOrAdminRole,
    is_admin,
)
from .serializers import (
    LeaveCancellationRequestSerializer,
    LeaveRequestSerializer,
    ManagerLeaveRequestSerializer,
    ReasonSerializer,
    RejectionReasonSerializer,
)
from .services import (
    approve_cancellation_request,
    approve_leave_request,
    reject_cancellation_request,
    reject_leave_request,
    request_leave_cancellation,
)


class LeaveRequestViewSet(
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = LeaveRequestSerializer

    def get_queryset(self):
        return (
            LeaveRequest.objects.filter(employee=self.request.user)
            .select_related('leave_type', 'reviewed_by', 'cancelled_by')
            .prefetch_related('cancellation_requests')
        )

    def get_permissions(self):
        permission_classes = {
            'create': CanSubmitLeave,
            'cancel': CanCancelOwnLeave,
        }
        permission_class = permission_classes.get(
            self.action,
            CanAccessLeaveRequest,
        )
        return [permission_class()]

    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        reason_serializer = ReasonSerializer(data=request.data)
        reason_serializer.is_valid(raise_exception=True)
        result = request_leave_cancellation(
            leave_request_id=self.get_object().pk,
            employee=request.user,
            reason=reason_serializer.validated_data.get('reason', ''),
        )
        if isinstance(result, LeaveRequest):
            serializer = LeaveRequestSerializer(
                result,
                context=self.get_serializer_context(),
            )
            return Response(serializer.data)
        serializer = LeaveCancellationRequestSerializer(result)
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class ManagerLeaveRequestViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = ManagerLeaveRequestSerializer

    def get_queryset(self):
        queryset = LeaveRequest.objects.select_related(
            'employee',
            'leave_type',
            'reviewed_by',
            'cancelled_by',
        ).prefetch_related('cancellation_requests')
        if is_admin(self.request.user):
            return queryset
        return queryset.filter(
            employee__employee_profile__manager__user_id=self.request.user.pk,
        )

    def get_permissions(self):
        permission_class = (
            CanReviewLeaveRequest
            if self.action in ('approve', 'reject')
            else IsManagerOrAdminRole
        )
        return [permission_class()]

    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        leave_request = self.get_object()
        approved = approve_leave_request(
            leave_request_id=leave_request.pk,
            manager=request.user,
        )
        return Response(self.get_serializer(approved).data)

    @action(detail=True, methods=['post'])
    def reject(self, request, pk=None):
        reason_serializer = RejectionReasonSerializer(data=request.data)
        reason_serializer.is_valid(raise_exception=True)
        leave_request = self.get_object()
        rejected = reject_leave_request(
            leave_request_id=leave_request.pk,
            manager=request.user,
            rejection_reason=reason_serializer.validated_data['rejection_reason'],
        )
        return Response(self.get_serializer(rejected).data)


class ManagerCancellationRequestViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = LeaveCancellationRequestSerializer

    def get_queryset(self):
        queryset = LeaveCancellationRequest.objects.select_related(
            'leave_request',
            'requested_by',
            'reviewed_by',
        )
        if is_admin(self.request.user):
            return queryset
        return queryset.filter(
            leave_request__employee__employee_profile__manager__user_id=(
                self.request.user.pk
            ),
        )

    def get_permissions(self):
        permission_class = (
            CanReviewCancellationRequest
            if self.action in ('approve', 'reject')
            else IsManagerOrAdminRole
        )
        return [permission_class()]

    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        cancellation = self.get_object()
        approved = approve_cancellation_request(
            cancellation_request_id=cancellation.pk,
            reviewer=request.user,
        )
        return Response(self.get_serializer(approved).data)

    @action(detail=True, methods=['post'])
    def reject(self, request, pk=None):
        reason_serializer = RejectionReasonSerializer(data=request.data)
        reason_serializer.is_valid(raise_exception=True)
        cancellation = self.get_object()
        rejected = reject_cancellation_request(
            cancellation_request_id=cancellation.pk,
            reviewer=request.user,
            rejection_reason=reason_serializer.validated_data[
                'rejection_reason'
            ],
        )
        return Response(self.get_serializer(rejected).data)
