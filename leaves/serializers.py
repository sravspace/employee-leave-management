from rest_framework import serializers

from .models import LeaveCancellationRequest, LeaveRequest, LeaveType
from .services import submit_leave_request


class LeaveTypeListSerializer(serializers.ModelSerializer):
    class Meta:
        model = LeaveType
        fields = ('id', 'name')
        read_only_fields = fields


class LeaveCancellationRequestSerializer(serializers.ModelSerializer):
    class Meta:
        model = LeaveCancellationRequest
        fields = (
            'id',
            'leave_request',
            'requested_by',
            'reason',
            'status',
            'reviewed_by',
            'rejection_reason',
            'created_at',
            'reviewed_at',
        )
        read_only_fields = fields


class ReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(
        max_length=1000,
        required=False,
        allow_blank=True,
    )


class RejectionReasonSerializer(serializers.Serializer):
    rejection_reason = serializers.CharField(max_length=1000)


class LeaveRequestSerializer(serializers.ModelSerializer):
    cancellation_requests = LeaveCancellationRequestSerializer(
        many=True,
        read_only=True,
    )
    leave_type = serializers.PrimaryKeyRelatedField(
        queryset=LeaveType.objects.filter(is_active=True),
    )

    protected_input_fields = frozenset({
        'id',
        'employee',
        'employee_id',
        'status',
        'requested_days',
        'days',
        'reviewed_by',
        'reviewed_at',
        'rejection_reason',
        'created_at',
        'updated_at',
        'cancellation_requests',
    })

    class Meta:
        model = LeaveRequest
        fields = (
            'id',
            'leave_type',
            'start_date',
            'end_date',
            'requested_days',
            'reason',
            'status',
            'rejection_reason',
            'created_at',
            'updated_at',
            'reviewed_at',
            'cancellation_requests',
        )
        read_only_fields = (
            'id',
            'requested_days',
            'status',
            'rejection_reason',
            'created_at',
            'updated_at',
            'reviewed_at',
            'cancellation_requests',
        )

    def to_internal_value(self, data):
        submitted_fields = self.protected_input_fields.intersection(data.keys())
        if submitted_fields:
            raise serializers.ValidationError({
                field: 'This field is read-only.'
                for field in sorted(submitted_fields)
            })
        return super().to_internal_value(data)

    def validate(self, attrs):
        start_date = attrs.get('start_date')
        end_date = attrs.get('end_date')
        if start_date and end_date and end_date < start_date:
            raise serializers.ValidationError({
                'end_date': 'End date cannot be before start date.',
            })
        return attrs

    def create(self, validated_data):
        return submit_leave_request(
            employee=self.context['request'].user,
            **validated_data,
        )


class ManagerLeaveRequestSerializer(LeaveRequestSerializer):
    employee_username = serializers.CharField(
        source='employee.username',
        read_only=True,
    )
    employee_name = serializers.CharField(
        source='employee.get_full_name',
        read_only=True,
    )

    class Meta(LeaveRequestSerializer.Meta):
        fields = (
            *LeaveRequestSerializer.Meta.fields,
            'employee_username',
            'employee_name',
        )
        read_only_fields = fields
