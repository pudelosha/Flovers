from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("readings", "0012_manufacturing_inventory")]
    operations = [migrations.AddField(
        model_name="physicaldevice", name="pairing_label_ciphertext",
        field=models.TextField(blank=True, default="", editable=False),
    )]
