import importlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.apps import apps
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.core.management import call_command
from rest_framework.test import APIClient

from plant_definitions.models import PlantDefinition, PlantDefinitionTranslation
from plant_definitions.tests.test_models import _plant


correction = importlib.import_module("plant_definitions.migrations.0007_correct_indonesian_common_names")
SEEDS = Path(__file__).resolve().parents[1] / "seed_data" / "plants"
EXPECTED = (
    ("anemone_coronaria", "Anemone coronaria", "Anemon opium", "Anemon mahkota"),
    ("eschscholzia_californica", "Eschscholzia californica", "opium Kalifornia", "Poppy California"),
    ("papaver_rhoeas", "Papaver rhoeas", "opium", "Poppy ladang"),
)


@pytest.mark.parametrize("slug,latin,before,after", EXPECTED)
def test_seed_has_species_appropriate_indonesian_name(slug, latin, before, after):
    seed = json.loads((SEEDS / f"{slug}.json").read_text(encoding="utf-8"))
    assert seed["latin"] == latin
    assert seed["translations"]["id"]["common_name"] == after
    assert before not in after


@pytest.mark.django_db
def test_name_update_is_targeted_and_idempotent_and_preserves_user_content():
    from django.contrib.auth import get_user_model
    from locations.models import Location
    from plant_instances.models import PlantInstance
    from reminders.models import Reminder, ReminderTask

    plants = []
    translations = []
    for slug, latin, before, after in EXPECTED:
        plant = _plant(external_id=slug, latin=latin, name="Keep catalogue name", water_interval_days=11,
                       image_hero="plants/hero/keep.jpg", traits=[{"key": "sun", "value": {"text": {"id": "Keep trait"}}}])
        plants.append(plant)
        translations.append(PlantDefinitionTranslation.objects.create(
            plant_definition=plant, language_code="id", common_name=before, description="Keep Indonesian description"))
        translations.append(PlantDefinitionTranslation.objects.create(
            plant_definition=plant, language_code="en", common_name=before, description="Keep English description"))
    other = _plant(external_id="unrelated_species", latin="Unrelated species")
    translations.append(PlantDefinitionTranslation.objects.create(
        plant_definition=other, language_code="id", common_name="opium", description="Keep unrelated species"))
    missing = _plant(external_id="untranslated_species", latin="Untranslated species")
    user = get_user_model().objects.create_user(email="catalogue-names@example.test", is_active=True)
    location = Location.objects.create(user=user, name="Room")
    instance = PlantInstance.objects.create(user=user, location=location, plant_definition=plants[0],
        display_name="My Anemon opium", notes="Keep notes", water_interval_days=17)
    reminder = Reminder.objects.create(user=user, plant=instance, type="water", start_date="2026-12-15", interval_value=17)
    ReminderTask.objects.create(user=user, reminder=reminder, due_date="2026-12-16", note="Keep task")
    definitions_before = list(PlantDefinition.objects.order_by("pk").values())
    translations_before = {row["id"]: row for row in PlantDefinitionTranslation.objects.values()}
    instances_before = list(PlantInstance.objects.values())
    reminders_before = list(Reminder.objects.values())
    tasks_before = list(ReminderTask.objects.values())
    schema = SimpleNamespace(connection=connection)
    assert correction.correct_indonesian_names(apps, schema) == 3
    assert correction.correct_indonesian_names(apps, schema) == 0
    for row in translations:
        expected = translations_before[row.pk]
        if row.language_code == "id" and row.plant_definition_id in {plant.pk for plant in plants}:
            expected["common_name"] = next(name for _, latin, _, name in EXPECTED if latin == row.plant_definition.latin)
    assert {row["id"]: row for row in PlantDefinitionTranslation.objects.values()} == translations_before
    assert list(PlantDefinition.objects.order_by("pk").values()) == definitions_before
    assert not PlantDefinitionTranslation.objects.filter(plant_definition=missing).exists()
    assert list(PlantInstance.objects.values()) == instances_before
    assert list(Reminder.objects.values()) == reminders_before
    assert list(ReminderTask.objects.values()) == tasks_before


@pytest.mark.django_db
def test_editorial_name_override_is_not_overwritten():
    plant = _plant(latin="Anemone coronaria", external_id="anemone_coronaria")
    row = PlantDefinitionTranslation.objects.create(plant_definition=plant, language_code="id",
        common_name="Reviewed editor name", description="Keep description")
    assert correction.correct_indonesian_names(apps, SimpleNamespace(connection=connection)) == 0
    row.refresh_from_db()
    assert row.common_name == "Reviewed editor name"


@pytest.mark.django_db
def test_missing_catalogue_is_not_seeded_by_the_correction():
    assert correction.correct_indonesian_names(apps, SimpleNamespace(connection=connection)) == 0
    assert not PlantDefinition.objects.exists() and not PlantDefinitionTranslation.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_real_forward_migration_corrects_preexisting_rows_and_api_responses():
    previous = [("plant_definitions", "0006_popular_strelitzia_alba")]
    latest = [("plant_definitions", "0007_correct_indonesian_common_names")]
    executor = MigrationExecutor(connection)
    try:
        executor.migrate(previous)
        historical = executor.loader.project_state(previous).apps
        definition = historical.get_model("plant_definitions", "PlantDefinition")
        translation = historical.get_model("plant_definitions", "PlantDefinitionTranslation")
        ids = []
        for slug, latin, before, after in EXPECTED:
            plant = definition.objects.create(external_id=slug, latin=latin, name="Keep source name",
                sun="high", water="low", difficulty="easy", popular=True)
            translation.objects.create(plant_definition=plant, language_code="id", common_name=before,
                description="Keep description")
            ids.append(plant.pk)
        executor = MigrationExecutor(connection)
        executor.migrate(latest)
        from django.contrib.auth import get_user_model
        user = get_user_model().objects.create_user(email="catalogue-api@example.test", is_active=True)
        client = APIClient()
        client.force_authenticate(user)
        for pk, (_, _, _, after) in zip(ids, EXPECTED):
            response = client.get(f"/plant-definitions/{pk}/profile/", {"lang": "id-ID"})
            assert response.status_code == 200
            assert response.json()["display_name"] == after
            assert response.json()["description"] == "Keep description"
        for endpoint in ("search-index", "popular"):
            response = client.get(f"/plant-definitions/{endpoint}/", {"lang": "id-ID"})
            assert response.status_code == 200
            assert {row["id"]: row["display_name"] for row in response.json()} == {
                pk: row[3] for pk, row in zip(ids, EXPECTED)
            }
        # A code rollback must not reintroduce the known translation mistakes.
        MigrationExecutor(connection).migrate(previous)
        assert list(translation.objects.order_by("pk").values_list("common_name", flat=True)) == [row[3] for row in EXPECTED]
        MigrationExecutor(connection).migrate(latest)
        assert translation.objects.count() == 3
    finally:
        MigrationExecutor(connection).migrate(latest)


@pytest.mark.django_db
@pytest.mark.parametrize("slug,latin,before,after", EXPECTED)
def test_explicit_translation_refresh_does_not_restore_the_bad_name(slug, latin, before, after):
    import io
    plant = _plant(external_id=slug, latin=latin)
    PlantDefinitionTranslation.objects.create(plant_definition=plant, language_code="id", common_name=after,
        description="Previous description")
    call_command("update_catalogue_translations", languages=["id"], apply=True, stdout=io.StringIO())
    row = PlantDefinitionTranslation.objects.get(plant_definition=plant, language_code="id")
    assert row.common_name == after and row.description != "Previous description"
