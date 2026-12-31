from pathlib import Path
import sys
import unittest

from ha_test_support import install_homeassistant_stubs


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
install_homeassistant_stubs()

from custom_components.homeon_energy_manager.pro_grid import build_pro_grid_balance  # noqa: E402


class ProGridBalanceTests(unittest.TestCase):
    def calculate(self, values=None, **options):
        readings = values if values is not None else {
            "sensor.deye_one": 1800, "sensor.deye_two": -600,
        }
        calls = []

        def read(entity_id, max_age_s):
            self.assertEqual(120, max_age_s)
            calls.append(entity_id)
            return readings.get(entity_id)

        result = build_pro_grid_balance(**({
            "source": "deye_sum",
            "deye_import_positive": ["sensor.deye_one", "sensor.deye_two"],
            "deye_export_positive": [],
            "external_entity": "sensor.pcc",
            "external_import_positive": True,
            "coverage_confirmed": False,
            "read_power_w": read,
        } | options))
        return result, calls

    def test_sum_is_signed_not_a_sum_of_absolute_values(self):
        data, _ = self.calculate()
        self.assertEqual(1200, data["pro_grid_net_w"])
        self.assertEqual(1200, data["pro_grid_import_w"])
        self.assertEqual(0, data["pro_grid_export_w"])
        self.assertEqual("DO WERYFIKACJI", data["pro_grid_status"])

    def test_three_inverters_with_mixed_signs_and_valid_zero(self):
        data, _ = self.calculate(
            {"sensor.deye_one": 200, "sensor.deye_two": 500, "sensor.deye_three": 0},
            deye_import_positive=["sensor.deye_one", "sensor.deye_three"],
            deye_export_positive=["sensor.deye_two"], coverage_confirmed=True,
        )
        self.assertEqual(-300, data["pro_grid_net_w"])
        self.assertEqual(300, data["pro_grid_export_w"])
        self.assertEqual("PODGLĄD", data["pro_grid_status"])

    def test_external_replaces_the_sum_and_has_a_separate_polarity(self):
        data, calls = self.calculate(
            {"sensor.pcc": 830}, source="external_meter", external_import_positive=False,
        )
        self.assertEqual(["sensor.pcc"], calls)
        self.assertEqual(830, data["pro_grid_export_w"])

    def test_missing_or_nonfinite_value_does_not_count_as_zero_or_fall_back(self):
        for invalid in (None, float("nan"), float("inf")):
            data, calls = self.calculate(
                {"sensor.deye_one": 1800, "sensor.deye_two": invalid, "sensor.pcc": 100}
            )
            self.assertIsNone(data["pro_grid_net_w"])
            self.assertEqual("BRAK POMIARU", data["pro_grid_status"])
            self.assertNotIn("sensor.pcc", calls)

    def test_duplicate_entity_is_rejected_before_sampling(self):
        data, calls = self.calculate(
            deye_import_positive=["sensor.deye_one"],
            deye_export_positive=["sensor.deye_one"],
        )
        self.assertEqual([], calls)
        self.assertIn("więcej niż raz", data["pro_grid_reason"])

    def test_disabled_means_no_sampling(self):
        data, calls = self.calculate(source="off")
        self.assertEqual([], calls)
        self.assertEqual("WYŁĄCZONE", data["pro_grid_status"])
