"""Real Redis across independent Python workers; only disposable loopback DB 2."""
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlsplit
import uuid

import pytest

BACKEND = Path(__file__).resolve().parents[2]


def disposable_redis_url():
    value = os.environ.get("CI_THROTTLE_REDIS_URL", "")
    if not value:
        if os.environ.get("GITHUB_ACTIONS") == "true":
            pytest.fail("Mandatory shared throttle tests require disposable Redis")
        pytest.skip("Real shared throttle tests require CI_THROTTLE_REDIS_URL")
    parsed = urlsplit(value)
    if parsed.scheme != "redis" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"} or parsed.path != "/2":
        pytest.fail("Throttle integration tests accept only disposable loopback Redis database 2")
    return value


WORKER = r'''import json, os, sys
os.environ.update(APP_ENV="test", LOAD_DOTENV="False", CI_DATABASE_URL="")
import django
django.setup()
from django.test import override_settings
from rest_framework import throttling
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory, force_authenticate
from rest_framework.views import APIView
from types import SimpleNamespace
url, prefix, kind = sys.argv[1:]
class Limited(throttling.UserRateThrottle if kind == "user" else throttling.AnonRateThrottle):
    rate = "5/minute"
    scope = "isolated-cross-worker-test"
class Endpoint(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [Limited]
    def get(self, request):
        return Response({"ok": True})
configuration = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": url,
    "KEY_PREFIX": prefix, "OPTIONS": {"socket_connect_timeout": 2, "socket_timeout": 2}}}
with override_settings(CACHES=configuration):
    statuses = []
    for i in range(3):
        request = APIRequestFactory().get("/synthetic/", REMOTE_ADDR="192.0.2.1")
        if kind == "user":
            force_authenticate(request, user=SimpleNamespace(pk=501, is_authenticated=True))
        statuses.append(Endpoint.as_view()(request).status_code)
    print(json.dumps(statuses))
'''


@pytest.mark.parametrize("kind", ["user", "anon"])
def test_two_api_worker_processes_share_the_same_redis_allowance(kind):
    url = disposable_redis_url()
    prefix = "flovers-throttle-test-"+uuid.uuid4().hex
    results = []
    for _ in range(2):
        worker = subprocess.run([sys.executable, "-c", WORKER, url, prefix, kind], cwd=BACKEND,
            env={**os.environ, "DJANGO_SETTINGS_MODULE": "app.ci_settings"}, capture_output=True, text=True, timeout=20)
        assert worker.returncode == 0, worker.stderr
        results.extend(json.loads(worker.stdout))
    assert results == [200]*5 + [429]


def test_shared_cache_outage_cannot_fall_back_to_per_worker_allowances():
    disposable_redis_url()  # this lane must have the real dependency available
    # A closed local socket simulates cache loss. No production service is used.
    import socket
    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        port = reserved.getsockname()[1]
        worker = subprocess.run([sys.executable, "-c", WORKER, f"redis://127.0.0.1:{port}/2",
            "flovers-throttle-failure-"+uuid.uuid4().hex, "anon"], cwd=BACKEND,
            env={**os.environ, "DJANGO_SETTINGS_MODULE": "app.ci_settings"}, capture_output=True, text=True, timeout=20)
    assert worker.returncode != 0
    assert "ConnectionError" in worker.stderr or "TimeoutError" in worker.stderr
    assert not worker.stdout.strip()
