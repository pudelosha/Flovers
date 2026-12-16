from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("readings", "0013_physicaldevice_pairing_label")]

    operations = [
        migrations.AddField(
            model_name="physicaldevice", name="identity_source",
            field=models.CharField(choices=[("factory", "Factory"), ("diy", "Personalized DIY firmware")],
                                   default="factory", editable=False, max_length=8),
        ),
        migrations.AddField(
            model_name="physicaldevice", name="personalization_device",
            field=models.OneToOneField(blank=True, editable=False, null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="firmware_personalization", to="readings.readingdevice"),
        ),
        migrations.AddField(
            model_name="physicaldevice", name="personalization_ciphertext",
            field=models.TextField(blank=True, default="", editable=False),
        ),
    ]
