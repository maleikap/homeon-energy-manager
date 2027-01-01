from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
import sys
import unittest

from ha_test_support import Clock, FakeEntry, FakeHass, WARSAW, install_homeassistant_stubs


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
install_homeassistant_stubs()

from custom_components.homeon_energy_manager.coordinator import HomeOnEnergyCoordinator
from custom_components.homeon_energy_manager.const import DOMAIN


class SharedDeyeExportTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        Clock.set(datetime(2027, 1, 2, 12, 0, tzinfo=WARSAW))
        hass = FakeHass()
        entry = FakeEntry(options={
            "pro_group_enabled": True, "pro_group_limit_w": 5000,
            "pro_group_limits_confirmed": True,
            "grid_connection_sensor": "binary_sensor.a_grid",
            "inverter_export_surplus_switch": "switch.a_solar_sell",
            "inverter_work_mode_select": "select.a_mode",
            "pro_group_first_export_cap": "number.a_cap",
            "pro_group_second_solar_sell": "switch.b_solar_sell",
            "pro_group_second_work_mode": "select.b_mode",
            "pro_group_second_grid": "binary_sensor.b_grid",
            "pro_group_second_export_cap": "number.b_cap",
        })
        self.store = {"enabled": True, "inverter_control": True, "dry_run": False, "deye_min_command_interval_seconds": 30}
        hass.data[DOMAIN] = {entry.entry_id: self.store}
        self.coordinator = HomeOnEnergyCoordinator.__new__(HomeOnEnergyCoordinator)
        self.coordinator.hass, self.coordinator.entry = hass, entry
        self.states, self.calls = hass.states, hass.services.calls
        for name in ("a", "b"):
            for entity, state, attrs in (
                (f"switch.{name}_solar_sell", "off", {}),
                (f"select.{name}_mode", "Zero Export To Load", {}),
                (f"binary_sensor.{name}_grid", "on", {}),
                (f"number.{name}_cap", "2.5", {"unit_of_measurement": "kW"}),
                (f"sensor.{name}_grid_power", "0", {"unit_of_measurement": "W"}),
            ):
                hass.entity_devices[entity] = name
                hass.states.set(entity, state, attrs)
        self.states.set("sun.sun", "above_horizon")
        self.states.set("sensor.current_sell_price", "0.70")
        self.data = {
            "mode": "PV_PRICE_EXPORT", "safe_mode": "OFF", "sell_price": 0.70,
            "sell_price_source_entity": "sensor.current_sell_price",
            "pro_grid_source": "deye_sum", "pro_grid_status": "PODGLĄD",
            "pro_grid_export_w": 0.0, "pro_grid_readings": {"sensor.a_grid_power": 0, "sensor.b_grid_power": 0},
        }

    async def refresh(self):
        return await self.coordinator._async_apply_site_control(dict(self.data))

    def open_both(self):
        self.states.set("switch.a_solar_sell", "on")
        self.states.set("switch.b_solar_sell", "on")

    async def test_opens_both_in_stages_without_writing_any_other_register(self):
        first = await self.refresh()
        self.assertEqual(5000, first["pro_group_budget_w"])
        self.assertEqual([("switch", "turn_on", {"entity_id": "switch.a_solar_sell"})], self.calls)
        await self.refresh()
        self.assertEqual(1, len(self.calls))
        Clock.set(Clock.now() + timedelta(seconds=31))
        await self.refresh()
        self.assertEqual(("switch", "turn_on", {"entity_id": "switch.b_solar_sell"}), self.calls[-1])
        self.assertEqual(2, len(self.calls))

    async def test_dry_run_does_not_open_or_close(self):
        self.store["dry_run"] = True
        opening = await self.refresh()
        self.assertIn("switch.a_solar_sell: ON", opening["pro_group_plan"])
        self.open_both()
        self.data["sell_price"] = -0.01
        stop = await self.refresh()
        self.assertIn("switch.b_solar_sell: OFF", stop["pro_group_plan"])
        self.assertEqual([], self.calls)

    async def test_hardware_caps_cannot_be_double_counted(self):
        self.open_both()
        self.states.set("number.a_cap", "2501", {"unit_of_measurement": "W"})
        result = await self.refresh()
        self.assertFalse(result["pro_group_allowed"])
        self.assertIn("przekracza limit", result["pro_group_reason"])
        self.assertEqual(["turn_off", "turn_off"], [service for _, service, _ in self.calls])

    async def test_falls_back_to_no_export_on_loss_of_either_grid_or_meter(self):
        for fault in ("voltage", "shared meter", "stale switch", "unsafe mode", "stale price", "battery trade"):
            with self.subTest(fault=fault):
                self.setUp()
                self.open_both()
                if fault == "voltage":
                    self.states.set("binary_sensor.b_grid", "off")
                elif fault == "shared meter":
                    self.data["pro_grid_export_w"] = None
                elif fault == "stale switch":
                    self.states.values["switch.b_solar_sell"].last_reported = Clock.now() - timedelta(hours=1)
                elif fault == "unsafe mode":
                    self.states.set("select.b_mode", "Export First")
                elif fault == "stale price":
                    self.states.values["sensor.current_sell_price"].last_reported = Clock.now() - timedelta(hours=3)
                elif fault == "battery trade":
                    self.store["battery_trade"] = True
                result = await self.refresh()
                self.assertFalse(result["pro_group_allowed"])
                self.assertEqual(["turn_off", "turn_off"], [service for _, service, _ in self.calls])

    async def test_common_connection_breach_closes_without_waiting_and_delays_reopening(self):
        self.open_both()
        self.store["pro_group_last_start"] = Clock.now().timestamp()
        self.data["pro_grid_export_w"] = 5010
        result = await self.refresh()
        self.assertEqual("PRZEKROCZENIE LIMITU", result["pro_group_status"])
        self.assertEqual(2, len(self.calls))
        self.data["pro_grid_export_w"] = 200
        await self.refresh()
        self.assertEqual(2, len(self.calls))

    async def test_unconfirmed_or_overlapping_measurement_never_enables(self):
        self.data["pro_grid_readings"] = {"sensor.a_grid_power": 0, "number.a_cap": 0}
        self.assertEqual("BLOKADA", (await self.refresh())["pro_group_status"])
        self.assertEqual([], self.calls)
        self.data["pro_grid_source"] = "external_meter"
        self.data["pro_grid_status"] = "DO WERYFIKACJI"
        self.assertEqual("BLOKADA", (await self.refresh())["pro_group_status"])
        self.assertEqual([], self.calls)
        self.data["pro_grid_status"] = "PODGLĄD"
        self.assertEqual("ZGODA DLA OBU", (await self.refresh())["pro_group_status"])
        self.assertEqual(1, len(self.calls))

    async def test_wrong_device_mapping_does_not_write_to_either_device(self):
        self.coordinator.entry.options["pro_group_second_export_cap"] = "number.a_cap"
        self.open_both()
        result = await self.refresh()
        self.assertEqual("BŁĘDNA KONFIGURACJA", result["pro_group_status"])
        self.assertEqual([], self.calls)

    async def test_opt_out_preserves_existing_single_inverter_executor(self):
        self.coordinator.entry.options["pro_group_enabled"] = False
        result = await self.refresh()
        self.assertEqual("WYŁĄCZONE", result["pro_group_status"])
        self.assertNotEqual("PRO_GROUP_PV_EXPORT", result["inverter_control_executor_mode"])
        self.assertTrue(all(call[2].get("entity_id") != "switch.b_solar_sell" for call in self.calls))
