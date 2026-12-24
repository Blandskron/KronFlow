from django.contrib import admin

from .models import EmailVerificationToken, MfaDevice, MfaRecoveryCode, PasswordResetToken, SigningKey


@admin.register(SigningKey)
class SigningKeyAdmin(admin.ModelAdmin):
    list_display = ["kid", "algorithm", "status", "expires_at", "rotated_at", "created_at"]
    search_fields = ["kid"]
    list_filter = ["status", "algorithm"]


admin.site.register(EmailVerificationToken)
admin.site.register(PasswordResetToken)
admin.site.register(MfaDevice)
admin.site.register(MfaRecoveryCode)
