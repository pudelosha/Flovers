"""Explicit, translation-only catalogue update. Never run on application startup."""
import copy
import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from plant_definitions.models import PlantDefinition, PlantDefinitionTranslation, PlantDefinitionTrait
from plant_definitions.management.commands.seed_plants import normalize_trait_key


class Command(BaseCommand):
    help = "Preview catalogue translation changes; --apply writes only translations for existing plants."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Commit the previewed translation-only update.")
        parser.add_argument("--languages", nargs="+", default=["id", "ru", "tr"])

    @transaction.atomic
    def handle(self, *args, **options):
        from django.conf import settings
        languages = options["languages"]
        if not languages or any(lang not in settings.SUPPORTED_LANGS or lang == "en" for lang in languages):
            raise CommandError("Select supported non-English language codes.")
        seed_dir = Path(__file__).resolve().parents[2] / "seed_data" / "plants"
        files = sorted(seed_dir.glob("*.json"))
        if not files:
            raise CommandError("Catalogue seed files are unavailable; no translations were changed.")
        changes = skipped = 0
        for path in files:
            data = json.loads(path.read_text(encoding="utf-8"))
            plant = PlantDefinition.objects.select_for_update().filter(latin=data["latin"]).first()
            if plant is None:
                skipped += 1
                continue  # This command must never create plants or attach images.
            for lang in languages:
                values = data.get("translations", {}).get(lang, {})
                if not all(values.get(field, "").strip() for field in ("common_name", "description")):
                    raise CommandError(f"Incomplete {lang} translation in {path.name}.")
                current = PlantDefinitionTranslation.objects.filter(plant_definition=plant, language_code=lang).first()
                if current is None or any(getattr(current, key) != values[key] for key in ("common_name", "description")):
                    changes += 1
                    if options["apply"]:
                        PlantDefinitionTranslation.objects.update_or_create(
                            plant_definition=plant, language_code=lang,
                            defaults={key: values[key] for key in ("common_name", "description")},
                        )
            source_traits = {normalize_trait_key(t["key"]): t["value"]["text"] for t in data["traits"]}

            def updated_traits(traits):
                result = copy.deepcopy(traits)
                for trait in result:
                    source = source_traits.get(normalize_trait_key(trait.get("key", "")))
                    target = trait.get("value", {}).get("text")
                    if source is not None and isinstance(target, dict):
                        for lang in languages:
                            if not source.get(lang):
                                raise CommandError(f"Missing trait {lang} in {path.name}.")
                            target[lang] = source[lang]
                return result

            traits = updated_traits(plant.traits)
            if traits != plant.traits:
                changes += 1
                if options["apply"]:
                    plant.traits = traits
                    plant.save(update_fields=["traits"])
            # Keep the optional normalized trait relation consistent as well.
            for relation in PlantDefinitionTrait.objects.select_for_update().filter(plant_definition=plant).select_related("trait"):
                new = updated_traits([{"key": relation.trait.key, "value": relation.value}])[0]["value"]
                if new != relation.value:
                    changes += 1
                    if options["apply"]:
                        relation.value = new
                        relation.save(update_fields=["value"])
        mode = "Applied" if options["apply"] else "Preview only"
        self.stdout.write(f"{mode}: {changes} translation changes; {skipped} absent catalogue plants skipped.")
