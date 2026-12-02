import json

import pytest
from django.conf import settings
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory

from core.languages import request_language
from core.renderers import LocalizedJSONRenderer, localize_errors


@pytest.mark.parametrize("language", settings.SUPPORTED_LANGS)
def test_error_catalogues_are_complete_and_keep_numeric_constraints(language):
    root = settings.BASE_DIR / "i18n/locales"
    english = json.loads((root / "en/api/messages.json").read_text(encoding="utf-8"))
    local = json.loads((root / language / "api/messages.json").read_text(encoding="utf-8"))
    assert local.keys() == english.keys()
    assert all(isinstance(value, str) and value.strip() for value in local.values())
    assert "32767" in local["Cooldown must be between 1 and 32767 minutes."]


@pytest.mark.parametrize("query,header,expected", [
    ("tr-TR", "ru", "tr"), ("ru_RU", "", "ru"), ("id-ID", "en", "id"),
    ("", "xx;q=1, tr-TR;q=0.8, en;q=0.2", "tr"),
    ("", "ru;q=0, id-ID;q=0.6", "id"), ("unsupported", "ru", "en"),
])
def test_request_language_normalizes_regions_and_honors_quality(query, header, expected):
    request = Request(APIRequestFactory().get("/", {"lang": query}, HTTP_ACCEPT_LANGUAGE=header))
    assert request_language(request) == expected


def test_localization_preserves_error_keys_codes_and_unknown_values():
    source = {"plant_id": ["Invalid plant."], "code": "Invalid plant.", "detail": "Unknown message", "retry": 3}
    assert localize_errors(source, {"Invalid plant.": "Translated"}) == {
        "plant_id": ["Translated"], "code": "Invalid plant.", "detail": "Unknown message", "retry": 3,
    }
    assert source["plant_id"] == ["Invalid plant."]


@pytest.mark.parametrize("language", ["id-ID", "ru-RU", "tr-TR"])
def test_renderer_translates_only_errors_and_keeps_success_payloads(language):
    renderer = LocalizedJSONRenderer()
    request = Request(APIRequestFactory().get("/", HTTP_ACCEPT_LANGUAGE=language))
    data = {"detail": "Invalid plant.", "code": "invalid_plant"}
    result = json.loads(renderer.render(data, renderer_context={"request": request, "response": Response(status=400)}))
    assert result["detail"] != data["detail"]
    assert result["code"] == "invalid_plant"
    assert json.loads(renderer.render(data, renderer_context={"request": request, "response": Response(status=200)})) == data


def test_previous_client_without_language_keeps_english_error_contract():
    data = {"detail": "Invalid plant.", "code": "invalid_plant"}
    request = Request(APIRequestFactory().get("/"))
    rendered = LocalizedJSONRenderer().render(data, renderer_context={"request": request, "response": Response(status=400)})
    assert json.loads(rendered) == data
