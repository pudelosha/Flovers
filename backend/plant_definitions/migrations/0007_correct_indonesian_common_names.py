"""Correct three imported Indonesian labels without rewriting catalogue content.

Only the exact mistranslations for these species are replaced. Missing rows and
subsequent editorial changes are left alone. Corrected labels intentionally stay
correct on rollback; reverting application code must not reintroduce the errors.

Species references (the Indonesian labels are descriptive translations):
https://plants.ces.ncsu.edu/plants/anemone-coronaria/
https://plants.ces.ncsu.edu/plants/eschscholzia-californica/
https://powo.science.kew.org/taxon/urn:lsid:ipni.org:names:306058-2/general-information
"""
from django.db import migrations


CORRECTIONS = (
    ("Anemone coronaria", "Anemon opium", "Anemon mahkota"),
    ("Eschscholzia californica", "opium Kalifornia", "Poppy California"),
    ("Papaver rhoeas", "opium", "Poppy ladang"),
)


def correct_indonesian_names(apps, schema_editor):
    translation = apps.get_model("plant_definitions", "PlantDefinitionTranslation")
    rows = translation.objects.using(schema_editor.connection.alias)
    changed = 0
    for latin, before, after in CORRECTIONS:
        changed += rows.filter(
            plant_definition__latin=latin, language_code="id", common_name=before,
        ).update(common_name=after)
    return changed


class Migration(migrations.Migration):
    dependencies = [("plant_definitions", "0006_popular_strelitzia_alba")]
    operations = [migrations.RunPython(correct_indonesian_names, migrations.RunPython.noop)]
