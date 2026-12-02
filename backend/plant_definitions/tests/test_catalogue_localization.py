import io
import json
import re
from collections import Counter
from pathlib import Path

import pytest
from django.conf import settings
from django.core.management import call_command
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory

from plant_definitions.models import PlantDefinition, PlantDefinitionTranslation
from plant_definitions.serializers import PlantDefinitionProfileSerializer
from plant_definitions.tests.test_models import _plant


SEEDS = Path(__file__).resolve().parents[1] / "seed_data" / "plants"


def test_entire_catalogue_has_all_supported_languages_without_corruption():
    paths = sorted(SEEDS.glob("*.json"))
    assert len(paths) >= 734
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8"))
        for language in settings.SUPPORTED_LANGS:
            translation = data["translations"].get(language, {})
            for field in ("common_name", "description"):
                text = translation.get(field, "")
                assert text.strip(), (path.name, language, field)
                assert "\ufffd" not in text and "??" not in text and "ZXQKEEP" not in text, (path.name, language, field)
            assert len(translation["common_name"]) <= 160
        for trait in data["traits"]:
            for language in settings.SUPPORTED_LANGS:
                text = trait["value"]["text"].get(language, "")
                assert text.strip() and len(text) <= 40, (path.name, trait["key"], language, text)
                assert not re.search(r"\?{2,}|\ufffd|ZXQKEEP", text)


def test_new_catalogue_descriptions_keep_all_numeric_guidance():
    for path in SEEDS.glob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        expected = Counter(re.findall(r"\d+", data["translations"]["en"]["description"]))
        for language in ("id", "ru", "tr"):
            assert Counter(re.findall(r"\d+", data["translations"][language]["description"])) == expected, (path.name, language)


def test_botanical_homonyms_are_translated_in_their_plant_context():
    for path in SEEDS.glob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        for trait in data["traits"]:
            text = trait["value"]["text"]
            if trait["key"] == "pests" and "scale" in text["en"].lower():
                assert "щитовк" in text["ru"].lower()
                assert "kabuklu bit" in text["tr"].lower()
                assert "kutu perisai" in text["id"].lower()
            if trait["key"] == "difficulty" and text["en"] == "Hard":
                assert text["tr"] == "Bakımı zor"
                assert text["ru"] == "Сложный уход"


@pytest.mark.django_db
@pytest.mark.parametrize("language", ["id-ID", "ru-RU", "tr-TR"])
def test_regional_language_requests_return_real_catalogue_translation(language):
    plant = _plant()
    base = language.split("-")[0]
    PlantDefinitionTranslation.objects.create(plant_definition=plant, language_code="en", common_name="English name", description="English description")
    PlantDefinitionTranslation.objects.create(plant_definition=plant, language_code=base, common_name="Local name", description="Local description")
    request = Request(APIRequestFactory().get("/", {"lang": language}))
    result = PlantDefinitionProfileSerializer(plant, context={"request": request}).data
    assert result["description"] == "Local description"


@pytest.mark.django_db
def test_partially_empty_translation_falls_back_field_by_field():
    plant = _plant()
    PlantDefinitionTranslation.objects.create(plant_definition=plant, language_code="en", common_name="English name", description="English description")
    PlantDefinitionTranslation.objects.create(plant_definition=plant, language_code="tr", common_name="Local name", description="")
    request = Request(APIRequestFactory().get("/", {"lang": "tr-TR"}))
    result = PlantDefinitionProfileSerializer(plant, context={"request": request}).data
    assert result["display_name"] == "Local name"
    assert result["description"] == "English description"


@pytest.mark.django_db
def test_translation_update_is_explicit_idempotent_and_preserves_care_and_media():
    data = json.loads((SEEDS / "monstera_deliciosa.json").read_text(encoding="utf-8"))
    plant = _plant(traits=[{"key": "sun", "value": {"text": {"en": "Administrator's text", "pl": "Keep Polish"}}}],
                   image_hero="plants/hero/keep.jpg", pruning_required=True, pruning_interval_days=99)
    before_count = PlantDefinition.objects.count()
    call_command("update_catalogue_translations", stdout=io.StringIO())
    assert not PlantDefinitionTranslation.objects.filter(plant_definition=plant).exists()
    call_command("update_catalogue_translations", apply=True, stdout=io.StringIO())
    plant.refresh_from_db()
    assert plant.traits[0]["value"]["text"]["en"] == "Administrator's text"
    assert plant.traits[0]["value"]["text"]["pl"] == "Keep Polish"
    assert plant.pruning_required and plant.pruning_interval_days == 99
    assert plant.image_hero.name == "plants/hero/keep.jpg"
    assert PlantDefinition.objects.count() == before_count
    for language in ("id", "ru", "tr"):
        row = PlantDefinitionTranslation.objects.get(plant_definition=plant, language_code=language)
        assert row.description == data["translations"][language]["description"]
    output = io.StringIO()
    call_command("update_catalogue_translations", apply=True, stdout=output)
    assert "0 translation changes" in output.getvalue()
