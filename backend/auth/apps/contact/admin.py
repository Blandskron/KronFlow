from django.conf import settings
from django.contrib import admin

from .models import ContactMessage


@admin.register(ContactMessage)
class ContactMessageAdmin(admin.ModelAdmin):
    list_display = ["email", "name", "company", "status", "created_at"]
    list_filter = ["status", "created_at"]
    search_fields = ["email", "name", "company", "phone"]
    readonly_fields = ["name", "email", "company", "phone", "message", "accept_terms", "ip_address", "user_agent", "created_at"]

    def has_module_permission(self, request):
        return settings.CONTACT_MODE == "auth" and super().has_module_permission(request)

    def has_view_permission(self, request, obj=None):
        return settings.CONTACT_MODE == "auth" and super().has_view_permission(request, obj)

    def has_change_permission(self, request, obj=None):
        return settings.CONTACT_MODE == "auth" and super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return settings.CONTACT_MODE == "auth" and super().has_delete_permission(request, obj)

    def has_add_permission(self, request):
        return settings.CONTACT_MODE == "auth" and super().has_add_permission(request)
