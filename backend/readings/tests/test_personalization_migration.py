"""Optional DIY delivery must not change existing factory/legacy bindings."""
import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor


@pytest.mark.django_db(transaction=True)
def test_personalization_upgrade_preserves_factory_identity_and_generates_no_secrets():
    executor = MigrationExecutor(connection)
    support = [node for node in executor.loader.graph.leaf_nodes() if node[0] != "readings"]
    before = support + [("readings", "0013_physicaldevice_pairing_label")]
    after = support + [("readings", "0014_personalized_diy_firmware")]
    executor.migrate(before)
    try:
        apps = executor.loader.project_state(before).apps
        physical = apps.get_model("readings", "PhysicalDevice").objects.create(
            hardware_id="SYNTHETIC_OLD_FACTORY", bootstrap_public_key="synthetic-public-key",
            provisioning_pop_digest="a" * 64, hardware_profile="esp32-c3-flovers-v1", hardware_revision="1",
            pairing_label_ciphertext="synthetic-existing-encrypted-label", binding_generation=7,
        )
        executor = MigrationExecutor(connection); executor.migrate(after)
        apps = executor.loader.project_state(after).apps
        current = apps.get_model("readings", "PhysicalDevice").objects.get(pk=physical.pk)
        assert current.identity_source == "factory"
        assert current.personalization_device_id is None and current.personalization_ciphertext == ""
        assert current.bootstrap_public_key == "synthetic-public-key" and current.binding_generation == 7
        assert current.pairing_label_ciphertext == "synthetic-existing-encrypted-label"
        assert apps.get_model("readings", "PhysicalDevice").objects.count() == 1
    finally:
        executor = MigrationExecutor(connection); executor.migrate(executor.loader.graph.leaf_nodes())
