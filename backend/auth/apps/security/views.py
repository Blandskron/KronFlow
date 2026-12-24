from django.contrib.auth import get_user_model
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import decorators, permissions, status, views, viewsets

from apps.audit.models import AuditLog
from apps.audit.services import audit
from apps.shared.permissions import IsPlatformAdminWithMfa
from apps.shared.responses import api_error, ok

from .models import SigningKey
from .serializers import (
    EmailConfirmSerializer,
    ForgotPasswordSerializer,
    InitialPasswordSerializer,
    MfaCodeSerializer,
    ResetPasswordSerializer,
    SigningKeySerializer,
)
from .services import (
    MfaAlreadyEnabled,
    generate_recovery_codes,
    jwks_payload,
    rotate_signing_key,
    send_password_reset_email,
    send_verification_email,
    setup_totp,
    verify_totp,
)

User = get_user_model()


class ForgotPasswordView(views.APIView):
    permission_classes = [permissions.AllowAny]
    throttle_scope = "password"

    @extend_schema(tags=["Auth - Password"], request=ForgotPasswordSerializer, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        serializer = ForgotPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = User.objects.filter(email__iexact=serializer.validated_data["email"]).first()
        if user:
            send_password_reset_email(user)
        else:
            audit(AuditLog.Event.PASSWORD_RESET_REQUESTED, request=request, email=serializer.validated_data["email"], user_exists=False)
        return ok({"sent": True})


class ResetPasswordView(views.APIView):
    permission_classes = [permissions.AllowAny]
    throttle_scope = "password"

    @extend_schema(tags=["Auth - Password"], request=ResetPasswordSerializer, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        serializer = ResetPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        if user is None:
            audit(AuditLog.Event.PASSWORD_RESET_REQUESTED, request=request, outcome="invalid_code")
            return api_error(
                status=400,
                error_code="TOKEN_INVALID",
                detail=ResetPasswordSerializer.INVALID_MESSAGE,
                errors=[{"field": "token", "code": "invalid", "message": ResetPasswordSerializer.INVALID_MESSAGE}],
            )
        audit(AuditLog.Event.PASSWORD_RESET_COMPLETED, request=request, user=user)
        audit(AuditLog.Event.PASSWORD_CHANGED, request=request, user=user)
        return ok({"reset": True})


class EmailResendView(views.APIView):
    throttle_scope = "password"

    @extend_schema(tags=["Auth - Email"], request=None, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        send_verification_email(request.user)
        return ok({"sent": True})


class EmailConfirmView(views.APIView):
    permission_classes = [permissions.AllowAny]
    throttle_scope = "email"

    @extend_schema(tags=["Auth - Email"], request=EmailConfirmSerializer, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        serializer = EmailConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        audit(AuditLog.Event.EMAIL_VERIFIED, request=request, user=user)
        audit(AuditLog.Event.ACCOUNT_ACTIVATED, request=request, user=user)
        return ok({"verified": True})


class InitialPasswordView(views.APIView):
    throttle_scope = "password"

    @extend_schema(tags=["Auth - Password"], request=InitialPasswordSerializer, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        serializer = InitialPasswordSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        audit(AuditLog.Event.ACCOUNT_ACTIVATED, request=request, user=user, action="initial_password_set")
        return ok({"password_set": True, "sessions_revoked": True})


class MfaSetupView(views.APIView):
    throttle_scope = "mfa"

    @extend_schema(tags=["Auth - MFA"], request=None, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        try:
            device, uri = setup_totp(request.user)
        except MfaAlreadyEnabled:
            return api_error(
                status=409,
                error_code="MFA_ALREADY_ENABLED",
                detail="MFA ya esta activo en esta cuenta; no se puede reemplazar el factor sin verificarlo.",
            )
        audit(AuditLog.Event.MFA, request=request, action="setup_started")
        return ok({"secret": device.secret, "otpauth_uri": uri})


class MfaConfirmView(views.APIView):
    throttle_scope = "mfa"

    @extend_schema(tags=["Auth - MFA"], request=MfaCodeSerializer, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        serializer = MfaCodeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if not verify_totp(request.user, serializer.validated_data["code"]):
            return api_error(status=400, error_code="MFA_INVALID_CODE", detail="Codigo MFA invalido.")
        request.user.mfa_device.confirmed_at = timezone.now()
        request.user.mfa_device.save(update_fields=["confirmed_at", "updated_at"])
        request.user.profile.mfa_enabled = True
        request.user.profile.mfa_confirmed_at = timezone.now()
        request.user.profile.save(update_fields=["mfa_enabled", "mfa_confirmed_at", "updated_at"])
        codes = generate_recovery_codes(request.user)
        audit(AuditLog.Event.MFA, request=request, action="confirmed")
        return ok({"confirmed": True, "recovery_codes": codes}, status=status.HTTP_201_CREATED)


class MfaVerifyView(views.APIView):
    throttle_scope = "mfa"

    @extend_schema(tags=["Auth - MFA"], request=MfaCodeSerializer, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        serializer = MfaCodeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return ok({"valid": verify_totp(request.user, serializer.validated_data["code"])})


class JwksView(views.APIView):
    permission_classes = [permissions.AllowAny]

    @extend_schema(tags=["Security - JWKS"], request=None, responses=OpenApiTypes.OBJECT)
    def get(self, request):
        return ok(jwks_payload())


@extend_schema_view(
    list=extend_schema(tags=["Security - Signing Keys"]),
    retrieve=extend_schema(tags=["Security - Signing Keys"]),
    rotate=extend_schema(tags=["Security - Signing Keys"]),
)
class SigningKeyViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = SigningKeySerializer
    permission_classes = [IsPlatformAdminWithMfa]

    def get_queryset(self):
        return SigningKey.objects.order_by("-created_at")

    @decorators.action(detail=False, methods=["post"])
    def rotate(self, request):
        key = rotate_signing_key(request=request)
        return ok(SigningKeySerializer(key).data, status=status.HTTP_201_CREATED)
