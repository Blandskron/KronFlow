import base64
import hashlib
import hmac
import json
import logging
import secrets
from datetime import timedelta
from hmac import compare_digest
from urllib.parse import quote

import pyotp
from django.conf import settings
from django.core.cache import cache
from django.core.mail import EmailMultiAlternatives, send_mail
from django.core.signing import BadSignature, Signer
from django.template.loader import render_to_string
from django.utils import timezone
from jwt.algorithms import RSAAlgorithm
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from apps.audit.models import AuditLog
from apps.audit.services import audit

from .models import EmailVerificationToken, MfaDevice, MfaRecoveryCode, PasswordResetToken, SigningKey

logger = logging.getLogger(__name__)


def hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _fernet(salt=None):
    source = getattr(settings, "SIGNING_KEY_ENCRYPTION_KEY", "") or settings.SECRET_KEY
    salt = salt or settings.SIGNING_KEY_ENCRYPTION_SALT
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=salt.encode(), info=b"signing-key-encryption").derive(source.encode())
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_private_key(private_key):
    return _fernet().encrypt(private_key.encode()).decode()


def _decrypt_with_known_salts(encrypted_private_key):
    """Return ``(plaintext, needs_reencryption)`` trying the current then legacy salts."""
    salts = [settings.SIGNING_KEY_ENCRYPTION_SALT, *getattr(settings, "SIGNING_KEY_ENCRYPTION_LEGACY_SALTS", [])]
    for index, salt in enumerate(dict.fromkeys(value for value in salts if value)):
        try:
            return _fernet(salt).decrypt(encrypted_private_key.encode()).decode(), index > 0
        except InvalidToken:
            continue
    try:
        return base64.b64decode(Signer().unsign(encrypted_private_key)).decode(), True
    except BadSignature as exc:
        raise ValueError("Private key signature invalid") from exc


def decrypt_private_key(encrypted_private_key):
    return _decrypt_with_known_salts(encrypted_private_key)[0]


def signing_private_key(signing_key):
    """Decrypt a managed signing key, upgrading legacy ciphertexts to the current salt."""
    private_key, outdated = _decrypt_with_known_salts(signing_key.encrypted_private_key)
    if outdated:
        SigningKey.objects.filter(pk=signing_key.pk).update(encrypted_private_key=encrypt_private_key(private_key))
    return private_key


def generate_rsa_key_pair():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_bytes = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public_bytes = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return private_bytes.decode(), public_bytes.decode()


def create_signing_key(kid=None, expires_at=None):
    private_key, public_key = generate_rsa_key_pair()
    kid = kid or f"kronflow-{timezone.now():%Y%m%d%H%M%S}-{secrets.token_hex(4)}"
    return SigningKey.objects.create(
        kid=kid,
        public_key=public_key,
        encrypted_private_key=encrypt_private_key(private_key),
        expires_at=expires_at or timezone.now() + timedelta(days=180),
    )


def get_active_signing_key():
    key = SigningKey.objects.filter(status=SigningKey.Status.ACTIVE, expires_at__gt=timezone.now()).order_by("-created_at").first()
    if key:
        return key
    return create_signing_key()


def rotate_signing_key(request=None, compatibility_days=14):
    now = timezone.now()
    SigningKey.objects.filter(status=SigningKey.Status.ACTIVE).update(status=SigningKey.Status.INACTIVE, rotated_at=now, expires_at=now + timedelta(days=compatibility_days))
    key = create_signing_key()
    audit(AuditLog.Event.SIGNING_KEY_ROTATED, request=request, kid=key.kid, compatibility_days=compatibility_days)
    return key


def jwks_payload():
    keys = []
    qs = SigningKey.objects.exclude(status=SigningKey.Status.REVOKED).filter(expires_at__gt=timezone.now())
    for signing_key in qs.order_by("-created_at"):
        public_key = serialization.load_pem_public_key(signing_key.public_key.encode())
        payload = json.loads(RSAAlgorithm.to_jwk(public_key))
        payload.update({"kid": signing_key.kid, "alg": signing_key.algorithm, "use": "sig"})
        keys.append(payload)
    return {"keys": keys}


def create_email_token(user):
    token = secrets.token_urlsafe(32)
    EmailVerificationToken.objects.create(user=user, token_hash=hash_token(token), expires_at=timezone.now() + timezone.timedelta(hours=2))
    return token


def password_reset_code_hash(user_id, code):
    """Keyed digest bound to the account: a 6-digit code is only meaningful for its owner."""
    message = f"password-reset:{user_id}:{normalize_password_reset_code(code)}".encode()
    return hmac.new(settings.SECRET_KEY.encode(), message, hashlib.sha256).hexdigest()


def normalize_password_reset_code(code):
    digits = "".join(ch for ch in str(code or "") if ch.isdigit())
    return f"{digits[:3]}-{digits[3:]}" if len(digits) == 6 else str(code or "").strip()


def create_password_reset_token(user):
    token = f"{secrets.randbelow(1000):03d}-{secrets.randbelow(1000):03d}"
    now = timezone.now()
    # A new code supersedes any outstanding one, so only one code per account can be guessed.
    PasswordResetToken.objects.filter(user=user, used_at__isnull=True).update(used_at=now)
    PasswordResetToken.objects.create(
        user=user,
        token_hash=password_reset_code_hash(user.pk, token),
        expires_at=now + timezone.timedelta(minutes=30),
    )
    return token


def send_verification_email(user):
    token = create_email_token(user)
    confirm_url = f"{settings.APP_PUBLIC_URL.rstrip('/')}/confirm-email?token={quote(token)}"
    context = {
        "confirm_url": confirm_url,
        "token": token,
        "user_email": user.email,
        "app_name": "KronFlow",
    }
    text_body = render_to_string("emails/email_verification.txt", context)
    html_body = render_to_string("emails/email_verification.html", context)
    try:
        email = EmailMultiAlternatives(
            "Verifica tu correo KronFlow",
            text_body,
            settings.DEFAULT_FROM_EMAIL,
            [user.email],
        )
        email.attach_alternative(html_body, "text/html")
        email.send(fail_silently=False)
    except Exception:
        logger.exception("No se pudo enviar email de verificacion a %s", user.email)
        if getattr(settings, "EMAIL_LOG_TOKEN_ON_FAILURE", False):
            logger.warning("Token de verificacion generado para entrega manual a %s: %s", user.email, token)
        return False
    audit(AuditLog.Event.EMAIL_VERIFICATION_SENT, user=user)
    return True


def send_password_reset_email(user):
    # One code per account every 60s: blocks mail bombing and code churn.
    if not cache.add(f"password-reset-mail:{user.pk}", True, timeout=60):
        return False
    token = create_password_reset_token(user)
    try:
        send_mail(
            "Recupera tu password KronFlow",
            f"Tu codigo de recuperacion es: {token}\n\nEste codigo vence en 30 minutos.",
            settings.DEFAULT_FROM_EMAIL,
            [user.email],
            fail_silently=False,
        )
    except Exception:
        logger.exception("No se pudo enviar email de recuperacion a %s", user.email)
        if getattr(settings, "EMAIL_LOG_TOKEN_ON_FAILURE", False):
            logger.warning("Token de recuperacion generado para entrega manual a %s: %s", user.email, token)
        return False
    audit(AuditLog.Event.PASSWORD_RESET_REQUESTED, user=user)
    return True


def setup_totp(user):
    profile = getattr(user, "profile", None)
    if profile is not None and profile.mfa_enabled:
        raise MfaAlreadyEnabled()
    secret = pyotp.random_base32()
    device, _ = MfaDevice.objects.update_or_create(user=user, defaults={"secret": secret, "confirmed_at": None})
    uri = pyotp.TOTP(device.secret).provisioning_uri(name=user.email, issuer_name="KronFlow")
    return device, uri


class MfaAlreadyEnabled(Exception):
    """Re-enrolling would silently replace the factor protecting the account."""


def verify_totp(user, code):
    """Validate a TOTP code once: a code accepted for a time step cannot be replayed."""
    device = getattr(user, "mfa_device", None)
    code = str(code or "").strip()
    if not device or len(code) != 6 or not code.isdigit():
        return False
    totp = pyotp.TOTP(device.secret)
    current = totp.timecode(timezone.now())
    for counter in (current, current - 1, current + 1):
        if compare_digest(totp.generate_otp(counter), code):
            return cache.add(f"mfa-totp-used:{user.pk}:{counter}", True, timeout=totp.interval * 3)
    return False


def verify_recovery_code(user, code):
    normalized = str(code or "").strip().upper().replace("-", "").replace(" ", "")
    if not normalized or len(normalized) > 16:
        return False
    used = MfaRecoveryCode.objects.filter(
        user=user, code_hash=hash_token(normalized), used_at__isnull=True
    ).update(used_at=timezone.now())
    if used:
        audit(AuditLog.Event.MFA, user=user, action="recovery_code_used")
    return bool(used)


def verify_second_factor(user, code):
    """Accept the authenticator code or, as a fallback, a single-use recovery code."""
    return verify_totp(user, code) or verify_recovery_code(user, code)


def generate_recovery_codes(user, count=10):
    MfaRecoveryCode.objects.filter(user=user, used_at__isnull=True).delete()
    plain_codes = []
    for _ in range(count):
        code = base64.b32encode(secrets.token_bytes(5)).decode().rstrip("=")
        plain_codes.append(code)
        MfaRecoveryCode.objects.create(user=user, code_hash=hash_token(code))
    return plain_codes
