from rest_framework.permissions import BasePermission

from .models import EmployeeProfile


def has_role(user, role):
    if not user or not user.is_authenticated:
        return False
    if role == EmployeeProfile.Role.ADMIN and user.is_superuser:
        return True
    return EmployeeProfile.objects.filter(user_id=user.pk, role=role).exists()


def is_admin(user):
    return has_role(user, EmployeeProfile.Role.ADMIN)


def is_manager(user):
    return has_role(user, EmployeeProfile.Role.MANAGER)


class CanSubmitLeave(BasePermission):
    def has_permission(self, request, view):
        return has_role(
            request.user,
            EmployeeProfile.Role.EMPLOYEE,
        ) or is_manager(request.user)


class IsAdminRole(BasePermission):
    def has_permission(self, request, view):
        return is_admin(request.user)


class IsManagerRole(BasePermission):
    def has_permission(self, request, view):
        return is_manager(request.user)


class IsManagerOrAdminRole(BasePermission):
    def has_permission(self, request, view):
        return is_manager(request.user) or is_admin(request.user)


class CanCancelOwnLeave(BasePermission):
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        return getattr(obj, 'employee_id', None) == request.user.pk


class CanAccessLeaveRequest(BasePermission):
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        employee_id = getattr(obj, 'employee_id', None)
        if employee_id is None:
            return False
        if is_admin(request.user) or employee_id == request.user.pk:
            return True
        if not is_manager(request.user):
            return False
        return EmployeeProfile.objects.filter(
            user_id=employee_id,
            manager__user_id=request.user.pk,
        ).exists()


class CanReviewLeaveRequest(BasePermission):
    def has_permission(self, request, view):
        return is_manager(request.user)

    def has_object_permission(self, request, view, obj):
        employee_id = getattr(obj, 'employee_id', None)
        if employee_id is None or employee_id == request.user.pk:
            return False
        return EmployeeProfile.objects.filter(
            user_id=employee_id,
            manager__user_id=request.user.pk,
        ).exists()


class CanReviewCancellationRequest(BasePermission):
    def has_permission(self, request, view):
        return is_manager(request.user) or is_admin(request.user)

    def has_object_permission(self, request, view, obj):
        leave_request = getattr(obj, 'leave_request', None)
        employee_id = getattr(leave_request, 'employee_id', None)
        if employee_id is None or employee_id == request.user.pk:
            return False
        if is_admin(request.user):
            return True
        if not is_manager(request.user):
            return False
        return EmployeeProfile.objects.filter(
            user_id=employee_id,
            manager__user_id=request.user.pk,
        ).exists()
