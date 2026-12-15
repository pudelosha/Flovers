from django.contrib import admin
from django.utils import timezone

from .models import UserReport


@admin.register(UserReport)
class UserReportAdmin(admin.ModelAdmin):
    list_display = ("id", "created_at", "reporter", "reported_user", "reason", "status", "email_status")
    list_filter = ("status", "reason", "email_status")
    list_select_related = ("reporter", "reported_user")
    search_fields = ("=id", "reporter__email", "reported_user__email", "description")
    readonly_fields = ("id", "reporter", "reported_user", "request_id", "reason", "description", "created_at", "closed_at",
                       "email_status", "email_attempts", "email_sent_at", "email_last_error")
    fields = (*readonly_fields[:8], "status", "resolution", *readonly_fields[8:])
    actions = ("mark_reviewing", "resolve_reports", "dismiss_reports", "retry_notification")

    def has_add_permission(self, request):
        return False

    def save_model(self, request, obj, form, change):
        obj.closed_at = (obj.closed_at or timezone.now()) if obj.status in {"resolved", "dismissed"} else None
        super().save_model(request, obj, form, change)

    @admin.action(description="Mark selected reports as under review")
    def mark_reviewing(self, request, queryset):
        queryset.update(status="reviewing", closed_at=None)

    @admin.action(description="Close selected reports as resolved")
    def resolve_reports(self, request, queryset):
        queryset.update(status="resolved", closed_at=timezone.now())

    @admin.action(description="Close selected reports as dismissed")
    def dismiss_reports(self, request, queryset):
        queryset.update(status="dismissed", closed_at=timezone.now())

    @admin.action(description="Retry failed operator email notifications")
    def retry_notification(self, request, queryset):
        queryset.filter(email_status="failed").update(email_status="pending", email_attempts=0,
            email_next_attempt_at=timezone.now(), email_claim_token="", email_lease_expires_at=None, email_last_error="")
