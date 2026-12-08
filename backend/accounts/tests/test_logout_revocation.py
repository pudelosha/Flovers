"""Server-side logout is per refresh token and compatible with existing clients."""
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import OperationalError
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from accounts.tasks import flush_expired_auth_tokens

pytestmark = pytest.mark.django_db


@pytest.fixture
def session():
    user = get_user_model().objects.create_user(email="logout@example.test", password="Synthetic-logout-password!", is_active=True)
    token = RefreshToken.for_user(user)
    return user, token


def logout(refresh, client=None):
    return (client or APIClient()).post(reverse("logout"), {"refresh": str(refresh)}, format="json")


def renew(refresh):
    return APIClient().post(reverse("token-refresh"), {"refresh": str(refresh)}, format="json")


def test_online_logout_prevents_reuse_and_repeated_logout_is_idempotent(session):
    user, refresh = session
    assert renew(refresh).status_code == 200
    response = logout(refresh)
    assert response.status_code == 204 and not response.content
    assert renew(refresh).status_code == 401
    assert logout(refresh).status_code == 204
    assert BlacklistedToken.objects.count() == 1
    assert BlacklistedToken.objects.get().token.jti == refresh["jti"]


def test_revocation_survives_fresh_clients_and_cache_clears(session):
    from django.core.cache import cache
    _, refresh = session
    assert logout(refresh).status_code == 204
    cache.clear()
    assert renew(refresh).status_code == 401


def test_logout_does_not_revoke_other_devices_or_new_logins(session):
    user, refresh = session
    second_device = RefreshToken.for_user(user)
    assert logout(refresh).status_code == 204
    assert renew(second_device).status_code == 200
    logged_in = APIClient().post(reverse("login"), {"email": user.email, "password": "Synthetic-logout-password!"}, format="json")
    assert logged_in.status_code == 200
    assert renew(logged_in.json()["data"]["refresh"]).status_code == 200
    assert renew(refresh).status_code == 401


def test_legacy_token_without_outstanding_registry_entry_can_be_revoked(session):
    _, refresh = session
    OutstandingToken.objects.all().delete()  # equivalent to a token issued before rollout
    assert renew(refresh).status_code == 200
    assert logout(refresh).status_code == 204
    assert renew(refresh).status_code == 401
    assert BlacklistedToken.objects.count() == 1


def test_logout_accepts_no_or_stale_access_credentials_and_never_uses_another_account(session):
    _, refresh = session
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION="Bearer expired-or-unrelated-access")
    assert logout(refresh, client).status_code == 204
    assert renew(refresh).status_code == 401


def test_current_refresh_contract_is_preserved_without_rotation(session):
    _, refresh = session
    for _ in range(2):
        response = renew(refresh)
        assert response.status_code == 200
        assert set(response.json()) == {"access"}
    assert not settings.SIMPLE_JWT["ROTATE_REFRESH_TOKENS"]
    assert not BlacklistedToken.objects.exists()


def test_access_tokens_keep_their_existing_short_lifetime_after_refresh_revocation(session):
    _, refresh = session
    access = str(refresh.access_token)
    assert logout(refresh).status_code == 204
    client = APIClient(); client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
    assert client.get(reverse("profile-settings")).status_code == 200
    assert renew(refresh).status_code == 401


@pytest.mark.parametrize("value", ["synthetic-not-a-token", "ey.not-a-signed-jwt.value"])
def test_invalid_tokens_are_noop_and_never_create_revocation_records(value):
    assert logout(value).status_code == 204
    assert not BlacklistedToken.objects.exists()
    assert not OutstandingToken.objects.exists()


def test_access_token_cannot_be_submitted_instead_of_refresh_token(session):
    user, refresh = session
    assert logout(AccessToken.for_user(user)).status_code == 204
    assert renew(refresh).status_code == 200
    assert not BlacklistedToken.objects.exists()


def test_expired_refresh_is_already_unusable_and_logout_does_not_resurrect_it(session):
    _, refresh = session
    refresh.set_exp(lifetime=timedelta(seconds=-1))
    assert logout(refresh).status_code == 204
    assert renew(refresh).status_code == 401
    assert not BlacklistedToken.objects.exists()


@pytest.mark.parametrize("payload", [{}, {"refresh": ""}, {"refresh": "x"*4097}, {"refresh": []}])
def test_missing_or_unbounded_logout_payload_is_rejected_without_state_changes(payload):
    assert APIClient().post(reverse("logout"), payload, format="json").status_code == 400
    assert not BlacklistedToken.objects.exists()


def test_revocation_database_failure_is_not_reported_as_success(session):
    _, refresh = session
    with patch.object(RefreshToken, "blacklist", side_effect=OperationalError("synthetic outage")):
        response = logout(refresh)
    assert response.status_code == 503
    assert "synthetic" not in str(response.data)
    assert not BlacklistedToken.objects.exists()


def test_logout_requires_post_and_is_available_under_both_existing_api_prefixes(session):
    _, refresh = session
    assert APIClient().get(reverse("logout")).status_code == 405
    assert APIClient().post("/api/auth/logout/", {"refresh": str(refresh)}, format="json").status_code == 204
    assert renew(refresh).status_code == 401


def test_logout_attempts_are_bounded_by_shared_ip_admission():
    results = [logout("not-a-real-token").status_code for _ in range(21)]
    assert results == [204]*20 + [429]


def test_expired_registry_and_blacklist_cleanup_preserves_live_revocations(session):
    user, live = session
    expired = RefreshToken.for_user(user)
    assert logout(live).status_code == logout(expired).status_code == 204
    OutstandingToken.objects.filter(jti=expired["jti"]).update(expires_at=timezone.now()-timedelta(seconds=1))
    flush_expired_auth_tokens()
    assert not OutstandingToken.objects.filter(jti=expired["jti"]).exists()
    assert not BlacklistedToken.objects.filter(token__jti=expired["jti"]).exists()
    assert BlacklistedToken.objects.filter(token__jti=live["jti"]).exists()
    assert renew(live).status_code == 401
    schedule = settings.CELERY_BEAT_SCHEDULE["flush-expired-auth-tokens-daily"]
    assert schedule["task"] == "accounts.tasks.flush_expired_auth_tokens"



def test_extra_identity_fields_cannot_revoke_a_different_session(session):
    user, target = session
    other = RefreshToken.for_user(user)
    response = APIClient().post(reverse("logout"), {"refresh": str(target), "jti": other["jti"], "user_id": user.pk}, format="json")
    assert response.status_code == 204
    assert renew(target).status_code == 401
    assert renew(other).status_code == 200


@pytest.mark.parametrize("language", settings.SUPPORTED_LANGS)
def test_revocation_storage_error_is_localized_without_exposing_token(session, language):
    import json
    _, refresh = session
    messages = json.loads((settings.BASE_DIR/"i18n/locales"/language/"api/messages.json").read_text(encoding="utf-8"))
    with patch.object(RefreshToken, "blacklist", side_effect=OperationalError("synthetic outage")):
        response = APIClient().post(reverse("logout"), {"refresh": str(refresh)}, format="json", HTTP_ACCEPT_LANGUAGE=language)
    assert response.status_code == 503
    assert response.json()["message"] == messages["Logout could not be completed. Please try again later."]
    assert chr(0xfffd) not in response.json()["message"] and "?" not in response.json()["message"]
    assert str(refresh) not in str(response.data)
