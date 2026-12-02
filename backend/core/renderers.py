"""Translate error prose at the response boundary, preserving API keys and codes."""
from functools import lru_cache
import json

from django.conf import settings
from rest_framework.renderers import JSONRenderer

from core.languages import request_language


@lru_cache(maxsize=32)
def _messages(language):
    path = settings.BASE_DIR / "i18n" / "locales" / language / "api" / "messages.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def localize_errors(value, messages, key=None):
    if key in {"code", "error_code", "status", "type", "id", "device_key", "hardware_id"}:
        return value
    if isinstance(value, dict):
        return {k: localize_errors(v, messages, k) for k, v in value.items()}
    if isinstance(value, list):
        return [localize_errors(v, messages, key) for v in value]
    if isinstance(value, str):
        return messages.get(str(value), value)
    return value


class LocalizedJSONRenderer(JSONRenderer):
    def render(self, data, accepted_media_type=None, renderer_context=None):
        context = renderer_context or {}
        response = context.get("response")
        if response is not None and response.status_code >= 400:
            language = request_language(context.get("request"))
            if language != "en":
                data = localize_errors(data, _messages(language))
        return super().render(data, accepted_media_type, renderer_context)
