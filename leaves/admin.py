from django import forms
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.exceptions import APIException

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
from .services import configure_leave_balance


User = get_user_model()


class EmployeeProfileAdminForm(forms.ModelForm):
    class Meta:
        model = EmployeeProfile
        fields = '__all__'

    def clean(self):
        cleaned_data = super().clean()
        manager = cleaned_data.get('manager')
        role = cleaned_data.get('role')

        if self.instance.pk and manager and manager.pk == self.instance.pk:
            self.add_error('manager', 'An employee cannot be their own manager.')
        if (
            self.instance.pk
            and role != EmployeeProfile.Role.MANAGER
            and self.instance.team_members.exists()
        ):
            self.add_error(
                'role',
                "Reassign this manager's team before changing their role.",
            )
        return cleaned_data


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    list_display = ('name',)
    search_fields = ('name',)
    ordering = ('name',)


@admin.register(EmployeeProfile)
class EmployeeProfileAdmin(admin.ModelAdmin):
    form = EmployeeProfileAdminForm
    list_display = ('employee_id', 'user', 'role', 'department', 'manager')
    list_filter = ('role', 'department')
    search_fields = (
        'employee_id',
        'user__username',
        'user__first_name',
        'user__last_name',
        'user__email',
    )
    autocomplete_fields = ('user', 'department')
    list_select_related = ('user', 'department', 'manager', 'manager__user')
    ordering = ('employee_id',)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == 'manager':
            kwargs['queryset'] = EmployeeProfile.objects.filter(
                role=EmployeeProfile.Role.MANAGER,
            ).select_related('user')
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


@admin.register(LeaveType)
class LeaveTypeAdmin(admin.ModelAdmin):
    list_display = ('name', 'is_active')
    list_filter = ('is_active',)
    search_fields = ('name',)
    ordering = ('name',)


@admin.register(LeavePolicy)
class LeavePolicyAdmin(admin.ModelAdmin):
    list_display = (
        'singleton_id',
        'count_weekends',
        'count_public_holidays',
        'allow_past_dates',
        'allow_approved_cancellation',
    )
    readonly_fields = ('singleton_id',)
    ordering = ('singleton_id',)

    def has_add_permission(self, request):
        return super().has_add_permission(request) and not LeavePolicy.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PublicHoliday)
class PublicHolidayAdmin(admin.ModelAdmin):
    list_display = ('date', 'name')
    search_fields = ('name',)
    ordering = ('date',)
    date_hierarchy = 'date'


class ReadOnlyInline(admin.TabularInline):
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class LeaveCancellationRequestInline(ReadOnlyInline):
    model = LeaveCancellationRequest
    fields = (
        'requested_by',
        'reason',
        'status',
        'reviewed_by',
        'rejection_reason',
        'created_at',
        'reviewed_at',
    )
    readonly_fields = fields


class LeaveRequestYearAllocationInline(ReadOnlyInline):
    model = LeaveRequestYearAllocation
    fields = ('year', 'days')
    readonly_fields = fields


class LeaveBalanceTransactionInline(ReadOnlyInline):
    model = LeaveBalanceTransaction
    fields = (
        'leave_request',
        'transaction_type',
        'days',
        'description',
        'created_by',
        'created_at',
    )
    readonly_fields = fields


@admin.register(LeaveRequest)
class LeaveRequestAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'employee',
        'leave_type',
        'start_date',
        'end_date',
        'requested_days',
        'status',
        'reviewed_by',
        'created_at',
    )
    list_filter = ('status', 'leave_type')
    search_fields = (
        'employee__username',
        'employee__first_name',
        'employee__last_name',
        'employee__email',
        'leave_type__name',
    )
    list_select_related = ('employee', 'leave_type', 'reviewed_by')
    ordering = ('-created_at',)
    date_hierarchy = 'start_date'
    readonly_fields = tuple(field.name for field in LeaveRequest._meta.fields)
    inlines = (LeaveCancellationRequestInline, LeaveRequestYearAllocationInline)
    actions = None

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(LeaveCancellationRequest)
class LeaveCancellationRequestAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'leave_request',
        'requested_by',
        'status',
        'reviewed_by',
        'created_at',
    )
    list_filter = ('status',)
    search_fields = (
        'leave_request__employee__username',
        'requested_by__username',
        'reviewed_by__username',
        'reason',
        'rejection_reason',
    )
    list_select_related = ('leave_request', 'requested_by', 'reviewed_by')
    ordering = ('-created_at',)
    readonly_fields = tuple(
        field.name for field in LeaveCancellationRequest._meta.fields
    )
    actions = None

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class LeaveBalanceAdminForm(forms.ModelForm):
    class Meta:
        model = LeaveBalance
        fields = ('employee', 'leave_type', 'year', 'total_allocated')

    def clean(self):
        cleaned_data = super().clean()
        employee = cleaned_data.get('employee')
        leave_type = cleaned_data.get('leave_type')
        year = cleaned_data.get('year')
        total_allocated = cleaned_data.get('total_allocated')

        if (
            employee is not None
            and leave_type is not None
            and year is not None
            and LeaveBalance.objects.filter(
                employee=employee,
                leave_type=leave_type,
                year=year,
            ).exclude(pk=self.instance.pk).exists()
        ):
            raise DjangoValidationError(
                'A balance already exists for this employee, type, and year.',
            )
        if (
            self.instance.pk
            and total_allocated is not None
            and total_allocated < self.instance.used
        ):
            self.add_error(
                'total_allocated',
                'Allocated leave cannot be less than leave already used.',
            )
        return cleaned_data


@admin.register(LeaveBalance)
class LeaveBalanceAdmin(admin.ModelAdmin):
    form = LeaveBalanceAdminForm
    list_display = (
        'employee',
        'leave_type',
        'year',
        'total_allocated',
        'used',
        'available',
    )
    list_filter = ('year', 'leave_type')
    search_fields = (
        'employee__username',
        'employee__first_name',
        'employee__last_name',
        'employee__email',
        'leave_type__name',
    )
    list_select_related = ('employee', 'leave_type')
    ordering = ('employee__username', '-year', 'leave_type__name')
    autocomplete_fields = ('employee', 'leave_type')
    readonly_fields = ('used', 'available')
    inlines = (LeaveBalanceTransactionInline,)

    def get_readonly_fields(self, request, obj=None):
        readonly_fields = list(super().get_readonly_fields(request, obj))
        if obj:
            readonly_fields.extend(('employee', 'leave_type'))
        return tuple(readonly_fields)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == 'employee':
            kwargs['queryset'] = User.objects.filter(
                employee_profile__isnull=False,
            )
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def save_model(self, request, obj, form, change):
        try:
            if change:
                balance = configure_leave_balance(
                    balance_id=obj.pk,
                    year=obj.year, 
                    total_allocated=obj.total_allocated,
                    admin=request.user,
                )
            else:
                balance = configure_leave_balance(
                    employee=obj.employee,
                    leave_type=obj.leave_type,
                    year=obj.year,
                    total_allocated=obj.total_allocated,
                    admin=request.user,
                )
        except APIException as error:
            raise DjangoValidationError(error.detail) from error

        obj.pk = balance.pk


@admin.register(LeaveBalanceTransaction)
class LeaveBalanceTransactionAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'balance',
        'transaction_type',
        'days',
        'leave_request',
        'created_by',
        'created_at',
    )
    list_filter = ('transaction_type', 'created_at')
    search_fields = (
        'balance__employee__username',
        'balance__employee__first_name',
        'balance__employee__last_name',
        'description',
    )
    list_select_related = ('balance', 'balance__employee', 'leave_request', 'created_by')
    ordering = ('-created_at',)
    readonly_fields = tuple(
        field.name for field in LeaveBalanceTransaction._meta.fields
    )
    actions = None

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(LeaveRequestYearAllocation)
class LeaveRequestYearAllocationAdmin(admin.ModelAdmin):
    list_display = ('leave_request', 'year', 'days')
    list_filter = ('year',)
    search_fields = (
        'leave_request__employee__username',
        'leave_request__employee__first_name',
        'leave_request__employee__last_name',
    )
    list_select_related = ('leave_request', 'leave_request__employee')
    ordering = ('-year', 'leave_request_id')
    readonly_fields = tuple(
        field.name for field in LeaveRequestYearAllocation._meta.fields
    )
    actions = None

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
