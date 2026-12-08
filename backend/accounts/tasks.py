from __future__ import annotations

from celery import shared_task
from django.conf import settings
from django.contrib.auth import get_user_model

from core.emailing import send_templated_email
from .utils import build_activation_link, build_password_reset_link

User = get_user_model()


def _normalize_lang(lang: str | None) -> str:
    default = getattr(settings, "EMAIL_DEFAULT_LANG", "en") or "en"
    if not lang:
        return default
    lang = str(lang).strip().lower()
    supported = set(getattr(settings, "SUPPORTED_LANGS", [])) or {default}
    return lang if lang in supported else default


def _get_user_lang(user) -> str:
    default = getattr(settings, "EMAIL_DEFAULT_LANG", "en") or "en"
    try:
        ps = getattr(user, "profile_settings", None)
        if ps and getattr(ps, "language", None):
            return _normalize_lang(ps.language)
    except Exception:
        pass
    return default


@shared_task
def send_activation_email_task(user_id: int, lang: str | None = None):
    user = User.objects.filter(pk=user_id, is_active=False).first()
    if user is None:
        return
    lang = _normalize_lang(lang) if lang else _get_user_lang(user)

    if not user.email:
        return

    link = build_activation_link(user)

    send_templated_email(
        to_email=user.email,
        template_name="accounts/activation",
        subject_key="accounts.activation.subject",
        lang=lang,
        context={
            "user": user,
            "link": link,  # template expects {{ link }}
        },
    )


@shared_task
def send_password_reset_email_task(user_id: int, lang: str | None = None):
    user = User.objects.filter(pk=user_id, is_active=True).first()
    if user is None:
        return
    lang = _normalize_lang(lang) if lang else _get_user_lang(user)

    if not user.email:
        return

    link = build_password_reset_link(user)

    send_templated_email(
        to_email=user.email,
        template_name="accounts/password_reset",
        subject_key="accounts.password_reset.subject",
        lang=lang,
        context={
            "user": user,
            "link": link,  # template expects {{ link }}
        },
    )


@shared_task
def send_email_change_task(request_id: str, nonce: str, lang: str | None = None):
    from django.utils import timezone
    from django.utils.crypto import constant_time_compare
    from urllib.parse import urlencode
    from .email_changes import make_confirmation_token
    from .models import PendingEmailChange
    from .security import opaque_key

    change = PendingEmailChange.objects.select_related("user").filter(pk=request_id, nonce=nonce).first()
    if (change is None or change.expires_at <= timezone.now() or not change.user.is_active or
            change.user.email != change.current_email or not constant_time_compare(
                change.password_fingerprint, opaque_key("email-change-password", change.user.password))):
        return
    lang = _normalize_lang(lang) if lang else _get_user_lang(change.user)
    # Browser confirmation works with existing installed clients and does not mutate on GET.
    link = settings.SITE_URL.rstrip("/") + "/auth/open/change-email/?" + urlencode({
        "token": make_confirmation_token(change), "lang": lang,
    })
    return send_templated_email(
        to_email=change.new_email, template_name="accounts/email_change",
        subject_key="accounts.email_change.subject", lang=lang,
        context={"user": change.user, "link": link},
    )


@shared_task
def flush_expired_auth_tokens():
    """Keep the built-in refresh-token registry bounded without restoring tokens."""
    from django.core.management import call_command
    call_command("flushexpiredtokens")
