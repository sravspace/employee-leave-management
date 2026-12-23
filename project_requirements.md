Install and settings
pip install djangorestframework djangorestframework-simplejwt
# config/settings.py
INSTALLED_APPS += ["rest_framework", "leaves"]
REST_FRAMEWORK = {
Full Stack Internship Roadmap | Page 27
 "DEFAULT_AUTHENTICATION_CLASSES": (
 "rest_framework_simplejwt.authentication.JWTAuthenticati on",
 ),
 "DEFAULT_PERMISSION_CLASSES": ("rest_framework.permissions.IsAuthenticated",),
 "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
 "PAGE_SIZE": 10,
}
leaves/models.py and serializers.py
# leaves/models.py
from django.conf import settings
from django.db import models
class LeaveRequest(models.Model):
 STATUS = [("P", "Pending"), ("A", "Approved"), ("R", "Rejected")]
 employee = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
 related_name="leave_requests")
 start_date = models.DateField()
 end_date = models.DateField()
 reason = models.CharField(max_length=300)
 status = models.CharField(max_length=1, choices=STATUS, default="P")
 reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
 on_delete=models.SET_NULL, related_name="+")
 created_at = models.DateTimeField(auto_now_add=True)
 @property
 def days(self):
 return (self.end_date - self.start_date).days + 1
# leaves/serializers.py
from rest_framework import serializers
from .models import LeaveRequest
class LeaveSerializer(serializers.ModelSerializer):
 days = serializers.IntegerField(read_only=True)
 employee_name = serializers.CharField(source="employee.username", read_only=True)
 class Meta:
 model = LeaveRequest
 fields = ["id", "employee_name", "start_date", "end_date", "days",
 "reason", "status", "created_at"]
 read_only_fields = ["status", "created_at"]
 def validate(self, data):
 if data["end_date"] < data["start_date"]:
 raise serializers.ValidationError("End date cannot be before start date.")
 return data
leaves/views.py, urls.py (permissions and approve action)
# leaves/views.py
from rest_framework import viewsets, permissions, status
from rest_framework.decorators import action
from rest_framework.response import Response
from .models import LeaveRequest
from .serializers import LeaveSerializer
class IsManager(permissions.BasePermission):
 def has_permission(self, request, view):
 return request.user.is_staff or request.user.groups.filter(name="Manager").exists()
class LeaveViewSet(viewsets.ModelViewSet):
 serializer_class = LeaveSerializer
 def get_queryset(self):
 qs = LeaveRequest.objects.select_related("employee")
 u = self.request.user
 is_mgr = u.is_staff or u.groups.filter(name="Manager").exists()
 return qs if is_mgr else qs.filter(employee=u) # employees see only theirs
Full Stack Internship Roadmap | Page 28
 def perform_create(self, serializer):
 serializer.save(employee=self.request.user)
 @action(detail=True, methods=["post"], permission_classes=[IsManager])
 def decide(self, request, pk=None):
 leave = self.get_object()
 decision = request.data.get("decision")
 if decision not in ("A", "R"):
 return Response({"detail": "decision must be A or R"},
 status=status.HTTP_400_BAD_REQUEST)
 leave.status, leave.reviewed_by = decision, request.user
 leave.save(update_fields=["status", "reviewed_by"])
 return Response(LeaveSerializer(leave).data)
# leaves/urls.py
from rest_framework.routers import DefaultRouter
from django.urls import path, include
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView
from .views import LeaveViewSet
router = DefaultRouter()
router.register("leaves", LeaveViewSet, basename="leave")
urlpatterns = [
 path("auth/token/", TokenObtainPairView.as_view()),
 path("auth/refresh/", TokenRefreshView.as_view()),
 path("", include(router.urls)),
]
# config/urls.py: path("api/", include("leaves.urls"))
Test with curl, then call from jQuery
curl -X POST http://127.0.0.1:8000/api/auth/token/ \
 -H "Content-Type: application/json" \
 -d '{"username":"asha","password":"your-password"}'
curl -X POST http://127.0.0.1:8000/api/leaves/ \
 -H "Authorization: Bearer <access-token>" -H "Content-Type: application/json" \
 -d '{"start_date":"2026-12-01","end_date":"2026-12-03","reason":"Family function"}'
// ---- jQuery front end (static/js/leaves.js) ----
var token = localStorage.getItem("access"); // training only; see security note below
function loadLeaves() {
 $.ajax({ url: "/api/leaves/", headers: { Authorization: "Bearer " + token } })
 .done(function (res) {
 var rows = res.results.map(function (l) {
 return "<tr><td>" + $("<div>").text(l.employee_name).html() + "</td><td>" +
 l.start_date + " to " + l.end_date + "</td><td>" + l.days + "</td><td>" +
 l.status + "</td></tr>";
 });
 $("#leaveBody").html(rows.join(""));
 })
 .fail(function (xhr) { alert("Error " + xhr.status); });
}
$(loadLeaves);
Security note: storing JWTs in localStorage is acceptable for a learning project but exposes tokens to
XSS in production. For real applications, prefer short-lived tokens and HttpOnly cookies, or Django
session authentication for same-site front ends. 

