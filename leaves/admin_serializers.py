from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from rest_framework import serializers
from rest_framework.validators import UniqueValidator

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


User = get_user_model()


class EmployeeProfileAdminSerializer(serializers.ModelSerializer):
    user_id = serializers.IntegerField(read_only=True)
    username = serializers.CharField(source='user.username', read_only=True)
    email = serializers.EmailField(source='user.email', required=False)
    first_name = serializers.CharField(
        source='user.first_name',
        required=False,
        allow_blank=True,
    )
    last_name = serializers.CharField(
        source='user.last_name',
        required=False,
        allow_blank=True,
    )
    is_active = serializers.BooleanField(source='user.is_active', required=False)
    manager = serializers.PrimaryKeyRelatedField(
        queryset=EmployeeProfile.objects.filter(role=EmployeeProfile.Role.MANAGER),
        allow_null=True,
        required=False,
    )

    class Meta:
        model = EmployeeProfile
        fields = (
            'id',
            'user_id',
            'username',
            'email',
            'first_name',
            'last_name',
            'is_active',
            'employee_id',
            'role',
            'department',
            'manager',
        )
        read_only_fields = ('id', 'user_id', 'username')

    def validate_manager(self, manager):
        if self.instance and manager == self.instance:
            raise serializers.ValidationError(
                'An employee cannot be their own manager.',
            )
        return manager

    def validate_role(self, role):
        if (
            self.instance
            and role != EmployeeProfile.Role.MANAGER
            and self.instance.team_members.exists()
        ):
            raise serializers.ValidationError(
                "Reassign this manager's team before changing their role.",
            )
        return role

    def update(self, instance, validated_data):
        user_data = validated_data.pop('user', {})
        instance = super().update(instance, validated_data)
        if user_data:
            for field, value in user_data.items():
                setattr(instance.user, field, value)
            instance.user.save(update_fields=tuple(user_data))
        return instance


class EmployeeCreateSerializer(serializers.Serializer):
    username = serializers.CharField(
        max_length=150,
        validators=[UniqueValidator(queryset=User.objects.all())],
    )
    password = serializers.CharField(write_only=True, min_length=8)
    email = serializers.EmailField()
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    employee_id = serializers.CharField(
        max_length=50,
        validators=[
            UniqueValidator(queryset=EmployeeProfile.objects.all()),
        ],
    )
    role = serializers.ChoiceField(
        choices=EmployeeProfile.Role.choices,
        default=EmployeeProfile.Role.EMPLOYEE,
    )
    department = serializers.PrimaryKeyRelatedField(
        queryset=Department.objects.all(),
        required=False,
        allow_null=True,
    )
    manager = serializers.PrimaryKeyRelatedField(
        queryset=EmployeeProfile.objects.filter(role=EmployeeProfile.Role.MANAGER),
        required=False,
        allow_null=True,
    )
    is_active = serializers.BooleanField(default=True, required=False)

    def validate_password(self, password):
        validate_password(password)
        return password

    def create(self, validated_data):
        profile_data = {
            'employee_id': validated_data.pop('employee_id'),
            'role': validated_data.pop('role'),
            'department': validated_data.pop('department', None),
            'manager': validated_data.pop('manager', None),
        }
        with transaction.atomic():
            user = User.objects.create_user(**validated_data)
            return EmployeeProfile.objects.create(user=user, **profile_data)


class DepartmentAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = Department
        fields = ('id', 'name')
        read_only_fields = ('id',)


class LeaveTypeAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = LeaveType
        fields = ('id', 'name', 'is_active')
        read_only_fields = ('id',)


class LeavePolicyAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = LeavePolicy
        fields = (
            'singleton_id',
            'count_weekends',
            'count_public_holidays',
            'allow_past_dates',
            'allow_approved_cancellation',
        )
        read_only_fields = ('singleton_id',)


class PublicHolidayAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = PublicHoliday
        fields = ('id', 'date', 'name')
        read_only_fields = ('id',)


class LeaveBalanceWriteSerializer(serializers.Serializer):
    employee = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.filter(employee_profile__isnull=False),
    )
    leave_type = serializers.PrimaryKeyRelatedField(
        queryset=LeaveType.objects.all(),
    )
    year = serializers.IntegerField(min_value=1, max_value=32767)
    total_allocated = serializers.IntegerField(min_value=0)


class LeaveBalanceAllocationSerializer(serializers.Serializer):
    total_allocated = serializers.IntegerField(min_value=0)


class LeaveBalanceAdminSerializer(serializers.ModelSerializer):
    employee_username = serializers.CharField(
        source='employee.username',
        read_only=True,
    )
    leave_type_name = serializers.CharField(
        source='leave_type.name',
        read_only=True,
    )
    available = serializers.IntegerField(read_only=True)

    class Meta:
        model = LeaveBalance
        fields = (
            'id',
            'employee',
            'employee_username',
            'leave_type',
            'leave_type_name',
            'year',
            'total_allocated',
            'used',
            'available',
        )
        read_only_fields = fields


class LeaveBalanceTransactionAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = LeaveBalanceTransaction
        fields = (
            'id',
            'balance',
            'leave_request',
            'transaction_type',
            'days',
            'description',
            'created_by',
            'created_at',
        )
        read_only_fields = fields


class AdminLeaveRequestSerializer(serializers.ModelSerializer):
    employee_username = serializers.CharField(
        source='employee.username',
        read_only=True,
    )
    employee_name = serializers.CharField(
        source='employee.get_full_name',
        read_only=True,
    )
    leave_type_name = serializers.CharField(
        source='leave_type.name',
        read_only=True,
    )

    class Meta:
        model = LeaveRequest
        fields = (
            'id',
            'employee',
            'employee_username',
            'employee_name',
            'leave_type',
            'leave_type_name',
            'start_date',
            'end_date',
            'requested_days',
            'reason',
            'status',
            'reviewed_by',
            'rejection_reason',
            'created_at',
            'updated_at',
            'reviewed_at',
            'cancelled_by',
            'cancelled_at',
        )
        read_only_fields = fields
