from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
import sys
import unittest

from ha_test_support import (
    Clock,
    FakeEntry,
    FakeHass,
    FakeState,
    WARSAW,
    install_homeassistant_stubs,
)


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
install_homeassistant_stubs()

from custom_components.homeon_energy_manager.const import DOMAIN  # noqa: E402
from custom_components.homeon_energy_manager.const import (  # noqa: E402
    CONF_BATTERY_VOLTAGE_SENSOR,
    CONF_GRID_CONNECTION_SENSOR,
    CONF_PV_FORECAST_TODAY_SENSOR,
    CONF_PV_FORECAST_TOMORROW_SENSOR,
    CONF_SELL_PRICE_SENSOR,
    DEFAULT_PSTRYK_SELL_PRICE_SENSOR,
    DEFAULT_PSTRYK_SELL_PRICE_TOMORROW_SENSOR,
    MODERN_PSTRYK_SELL_PRICE_SENSOR,
    MODERN_PSTRYK_SELL_PRICE_SCHEDULE_SENSOR,
)
from custom_components.homeon_energy_manager.coordinator import (  # noqa: E402
    HomeOnEnergyCoordinator,
)
from custom_components.homeon_energy_manager.sensor import HomeOnSensor  # noqa: E402
from custom_components.homeon_energy_manager.learning import (  # noqa: E402
    monthly_full_charge_state,
    update_learning,
)


BUY = "sensor.test_buy"
SELL = "sensor.test_sell"


def rows(start: datetime, prices: list[float]) -> list[dict]:
    return [
        {
            "start": (start + timedelta(hours=index)).isoformat(),
            "end": (start + timedelta(hours=index + 1)).isoformat(),
            "price": price,
        }
        for index, price in enumerate(prices)
    ]


class BehavioralManagerSimulationTests(unittest.IsolatedAsyncioTestCase):
    def make_coordinator(self, now: datetime, runtime: dict | None = None):
        Clock.set(now)
        hass = FakeHass()
        entry = FakeEntry()
        hass.data = {
            DOMAIN: {
                entry.entry_id: {
                    "enabled": True,
                    "dry_run": False,
                    "inverter_control": True,
                    "battery_trade": True,
                    "profit_mode": True,
                    "deye_min_command_interval_seconds": 0,
                    "deye_max_changes_per_run": 20,
                    "inverter_discharge_current_a": 120,
                    "inverter_charge_current_a": 80,
                    "inverter_safe_discharge_current_a": 20,
                    "min_soc": 16,
                    **(runtime or {}),
                }
            }
        }
        coordinator = HomeOnEnergyCoordinator.__new__(HomeOnEnergyCoordinator)
        coordinator.hass = hass
        coordinator.entry = entry
        return coordinator

    @staticmethod
    def set_prices(coordinator, start: datetime, buy: list[float], sell: list[float]):
        coordinator.hass.states.set(BUY, buy[0], {"today_prices": rows(start, buy)})
        coordinator.hass.states.set(SELL, sell[0], {"today_prices": rows(start, sell)})

    def test_long_ems_decision_keeps_valid_state_and_full_text(self):
        coordinator = self.make_coordinator(datetime(2027, 1, 1, 15, 0, tzinfo=WARSAW))
        value = "Rezerwa na jutro. " + "Wybrane godziny ładowania, cena zakupu. " * 12
        coordinator.data = {"reason": value}
        sensor = HomeOnSensor(coordinator, coordinator.entry, "reason", "Decyzja EMS", None, "")

        self.assertEqual(value[:254] + "…", sensor.native_value)
        self.assertEqual({"full_text": value}, sensor.extra_state_attributes)
        coordinator.data["reason"] = value[:255]
        self.assertEqual(value[:255], sensor.native_value)
        self.assertIsNone(sensor.extra_state_attributes)

    def test_pv_forecast_distinguishes_valid_zero_unavailable_and_not_configured(self):
        coordinator = self.make_coordinator(datetime(2027, 1, 1, 15, 0, tzinfo=WARSAW))
        self.assertEqual("NIESKONFIGUROWANA", coordinator._pv_forecast_inputs()[2])
        coordinator.entry.options.update(
            {
                CONF_PV_FORECAST_TODAY_SENSOR: "sensor.forecast_today",
                CONF_PV_FORECAST_TOMORROW_SENSOR: "sensor.forecast_tomorrow",
            }
        )
        states = coordinator.hass.states
        states.set("sensor.forecast_tomorrow", "unavailable")
        self.assertEqual((None, None, "NIEDOSTĘPNA"), coordinator._pv_forecast_inputs()[:3])

        states.set("sensor.forecast_today", "0", {"unit_of_measurement": "kWh"})
        self.assertEqual((0.0, None, "CZĘŚCIOWA"), coordinator._pv_forecast_inputs()[:3])

        states.set("sensor.forecast_tomorrow", "32.3", {"unit_of_measurement": "kWh"})
        today, tomorrow, status, sources = coordinator._pv_forecast_inputs()
        self.assertEqual((0.0, 32.3, "OK"), (today, tomorrow, status))
        self.assertEqual("sensor.forecast_tomorrow", sources["tomorrow_entity"])
        self.assertTrue(sources["today_available"])

    def test_night_plan_charges_before_three_oclock_heat_pump(self):
        now = datetime(2026, 1, 10, 0, 5, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        prices = [0.55, 0.45, 0.65, 0.80, 0.35, 1.10, 1.50]
        self.set_prices(coordinator, now.replace(minute=0), prices, prices)
        profile = {
            f"{hour:02d}": {"avg_load_w": 400.0}
            for hour in range(24)
        }
        profile["03"] = {"avg_load_w": 5000.0}

        plan = coordinator._cheap_grid_charge_plan(
            BUY, prices[0], soc=35.0, target_soc=75.0,
            battery_capacity_kwh=30.0, reserve_ready_by_hour=3,
            minimum_soc=16.0, expected_net_load_w=400.0,
            hourly_profile=profile,
        )

        self.assertTrue(plan["schedule_available"])
        self.assertIn("01:00", plan["windows"])
        self.assertNotIn("04:00", plan["windows"])
        self.assertLessEqual(plan["required_hours"], 2)

    def test_manager_waits_for_cheaper_hour_when_battery_can_survive(self):
        now = datetime(2026, 1, 10, 0, 5, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        prices = [1.10, 0.80, 0.60, 0.40, 0.75, 1.20]
        self.set_prices(coordinator, now.replace(minute=0), prices, prices)

        plan = coordinator._cheap_grid_charge_plan(
            BUY, prices[0], soc=65.0, target_soc=80.0,
            battery_capacity_kwh=30.0, reserve_ready_by_hour=6,
            minimum_soc=16.0, expected_net_load_w=300.0,
            hourly_profile={},
        )

        self.assertFalse(plan["charge_now"])
        self.assertIn("03:00", plan["windows"])
        self.assertNotIn("00:00", plan["windows"])

    def test_missed_deadline_recovers_only_near_protected_floor(self):
        now = datetime(2026, 1, 10, 4, 0, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        prices = [1.40, 0.35, 0.40]
        self.set_prices(coordinator, now, prices, prices)

        safe_plan = coordinator._cheap_grid_charge_plan(
            BUY, prices[0], soc=55.0, target_soc=75.0,
            battery_capacity_kwh=30.0, reserve_ready_by_hour=3,
            minimum_soc=16.0, expected_net_load_w=400.0,
            hourly_profile={},
        )
        emergency_plan = coordinator._cheap_grid_charge_plan(
            BUY, prices[0], soc=18.0, target_soc=75.0,
            battery_capacity_kwh=30.0, reserve_ready_by_hour=3,
            minimum_soc=16.0, expected_net_load_w=400.0,
            hourly_profile={},
        )

        self.assertFalse(safe_plan["recover_missed_reserve_now"])
        self.assertFalse(safe_plan["charge_now"])
        self.assertTrue(emergency_plan["recover_missed_reserve_now"])
        self.assertTrue(emergency_plan["charge_now"])

    def test_low_soc_uses_cheaper_hour_before_morning_price_rise(self):
        """Do not trust an unrealistically low load estimate close to minimum SOC."""
        now = datetime(2026, 10, 15, 5, 0, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        prices = [
            1.09, 1.35, 1.55, 1.40, 0.40, 0.35, 0.30, 0.45,
            0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85,
            0.90, 0.95, 1.00, 0.90, 0.80, 0.70, 0.60, 0.50,
        ]
        self.set_prices(coordinator, now, prices, prices)

        plan = coordinator._cheap_grid_charge_plan(
            BUY, prices[0], soc=25.0, target_soc=75.0,
            battery_capacity_kwh=30.0, reserve_ready_by_hour=3,
            minimum_soc=16.0, expected_net_load_w=200.0,
            hourly_profile={},
        )

        self.assertTrue(plan["charge_now"])
        self.assertTrue(plan["predictive_precharge"])
        self.assertIn("05:00 (1.090 PLN/kWh)", plan["windows"])
        self.assertNotEqual("05:00", plan["predicted_depletion_by"])

    def test_started_hour_counts_only_remaining_minutes(self):
        now = datetime(2026, 1, 10, 4, 55, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        prices = [0.20, 0.90]
        self.set_prices(coordinator, now.replace(minute=0), prices, prices)

        plan = coordinator._cheap_grid_charge_plan(
            BUY, prices[0], soc=20.0, target_soc=60.0,
            battery_capacity_kwh=30.0, reserve_ready_by_hour=6,
            minimum_soc=16.0, expected_net_load_w=500.0,
            hourly_profile={},
        )

        self.assertGreater(plan["missing_kwh"], 6.0)
        self.assertIn("05:00", plan["windows"])

    def test_good_pv_can_wait_for_cheaper_daytime_grid_price(self):
        now = datetime(2026, 10, 21, 0, 0, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        prices = [
            0.97, 0.95, 0.93, 0.92, 0.94, 1.00, 1.10, 1.20,
            1.05, 0.85, 0.65, 0.55, 0.60, 0.70, 0.80, 0.90,
        ]
        self.set_prices(coordinator, now, prices, prices)

        plan = coordinator._cheap_grid_charge_plan(
            BUY, prices[0], soc=40.0, target_soc=19.0,
            battery_capacity_kwh=15.0, reserve_ready_by_hour=16,
            minimum_soc=16.0, expected_net_load_w=200.0,
            hourly_profile={},
        )

        self.assertFalse(plan["charge_now"])
        self.assertIn("11:00", plan["windows"])
        self.assertNotIn("00:00", plan["windows"])
        self.assertLess(plan["grid_charge_target_soc"], 95.0)

    def test_grid_savings_respects_remaining_slot_power_and_known_future_prices(self):
        now = datetime(2026, 12, 24, 5, 48, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        prices = [0.33, 0.41, 0.39, 0.53] + [0.86] * 15
        self.set_prices(coordinator, now.replace(minute=0), prices, prices)
        args = dict(
            soc=33.0, capacity_kwh=30.0, floor_soc=18.0, charge_kw=6.0,
            load_kw=1.5, hourly_profile={}, pv_today_kwh=1.0, pv_tomorrow_kwh=None,
        )

        plan = dict(coordinator._grid_savings_plan(BUY, prices[0], **args))
        current = next(slot for slot in plan if slot.start.hour == 5)
        self.assertAlmostEqual(1.2, plan[current], places=2)
        self.assertTrue(all(slot.start.hour < 9 for slot in plan))
        self.assertGreater(sum(plan.values()), 8.0)

        states = coordinator.hass.states
        gap_prices = rows(now.replace(minute=0), prices)
        del gap_prices[2]
        states.set(BUY, prices[0], {"today_prices": gap_prices})
        self.assertEqual([], coordinator._grid_savings_plan(BUY, prices[0], **args))

    def test_grid_savings_does_not_buy_when_pv_covers_load_or_spread_is_too_small(self):
        now = datetime(2026, 12, 24, 5, 0, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        prices = [0.33, 0.41, 0.39, 0.53] + [0.86] * 15
        self.set_prices(coordinator, now, prices, prices)
        args = dict(
            soc=65.0, capacity_kwh=30.0, floor_soc=18.0, charge_kw=6.0,
            load_kw=1.0, hourly_profile={}, pv_today_kwh=40.0, pv_tomorrow_kwh=None,
        )
        self.assertEqual([], coordinator._grid_savings_plan(BUY, prices[0], **args))
        self.assertEqual([], coordinator._grid_savings_plan(BUY, prices[0], **(args | {"pv_today_kwh": None})))
        flat = [0.60, 0.62] + [0.65] * 17
        self.set_prices(coordinator, now, flat, flat)
        self.assertEqual([], coordinator._grid_savings_plan(
            BUY, flat[0], **(args | {"pv_today_kwh": 0.0, "soc": 33.0}),
        ))

    def test_grid_savings_prefers_cheaper_daytime_purchase_before_evening_peak(self):
        now = datetime(2026, 12, 24, 5, 0, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        prices = [0.80] * 6 + [0.32, 0.31, 0.33] + [1.35] * 10
        self.set_prices(coordinator, now, prices, prices)
        plan = coordinator._grid_savings_plan(
            BUY, prices[0], soc=65.0, capacity_kwh=30.0, floor_soc=18.0, charge_kw=6.0,
            load_kw=1.5, hourly_profile={}, pv_today_kwh=0.0, pv_tomorrow_kwh=None,
        )
        self.assertTrue(plan)
        self.assertTrue(all(slot.start.hour in {11, 12, 13} for slot, _ in plan))

    def test_grid_savings_weak_pv_trajectory_reduces_expensive_import(self):
        start = datetime(2026, 12, 24, 5, 0, tzinfo=WARSAW)
        prices = [0.33, 0.39, 0.38, 0.50] + [0.86] * 15
        coordinator = self.make_coordinator(start)
        capacity, floor, efficiency, load = 30.0, 5.4, 0.94, 1.5

        def replay(use_plan: bool) -> float:
            energy, expensive_import = capacity * 0.33, 0.0
            for index, price in enumerate(prices):
                now = start + timedelta(hours=index)
                Clock.set(now)
                coordinator.hass.states.set(BUY, price, {"today_prices": rows(start, prices)})
                plan = coordinator._grid_savings_plan(
                    BUY, price, soc=energy / capacity * 100, capacity_kwh=capacity,
                    floor_soc=18, charge_kw=6, load_kw=load, hourly_profile={},
                    pv_today_kwh=0.0, pv_tomorrow_kwh=None,
                ) if use_plan else []
                bought = next((kwh for slot, kwh in plan if slot.start == now), 0.0)
                if bought > 0.0:
                    self.assertLess(index, 4)
                    self.assertLessEqual(bought, 6.0)
                supplied = min(load, max(0.0, energy - floor) * efficiency)
                energy -= supplied / efficiency
                energy += bought
                self.assertLessEqual(energy, capacity * 0.95)
                if index >= 4:
                    expensive_import += load - supplied
            return expensive_import

        self.assertLess(replay(True), replay(False) - 8.0)

    async def test_manager_uses_cheap_hours_after_reserve_deadline_to_avoid_daytime_import(self):
        now = datetime(2026, 12, 24, 6, 20, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now, runtime={
            "dry_run": True, "monthly_full_charge": False, "battery_trade": False,
            "grid_charge_planning_power_kw": 6.0, "battery_capacity_kwh": 30.0,
        })
        coordinator.entry.data.update({
            "soc_sensor": "sensor.test_soc", "battery_power_sensor": "sensor.test_battery_power",
            "pv_power_sensor": "sensor.test_pv_power", "load_power_sensor": "sensor.test_load_power",
            "grid_power_sensor": "sensor.test_grid_power", "buy_price_sensor": BUY,
            "sell_price_sensor": SELL, "pv_forecast_today_sensor": "sensor.test_pv_today",
            "pv_forecast_tomorrow_sensor": "sensor.test_pv_tomorrow",
        })
        self.configure_solarman_tou_slots(coordinator)
        states = coordinator.hass.states
        for key, value in {
            "soc": 33, "battery_power": 1500, "pv_power": 0,
            "load_power": 1500, "grid_power": 0, "pv_today": 1, "pv_tomorrow": 1,
        }.items():
            states.set(f"sensor.test_{key}", value)
        prices = [0.33, 0.40, 0.53] + [0.95] * 15
        self.set_prices(coordinator, now.replace(minute=0), prices, [0.40] * len(prices))

        result = await coordinator._async_update_data()

        self.assertEqual("CHEAP_CHARGE", result["mode"])
        self.assertIn("Tani zakup dla domu", result["reason"])
        self.assertIn("06:00", result["grid_savings_windows"])
        self.assertGreater(result["cheap_charge_grid_target_soc"], 33.0)
        self.assertLessEqual(result["cheap_charge_grid_target_soc"], 33.0 + 4.0 / 30.0 * 100.0)
        self.assertEqual(6.0, result["cheap_charge_estimated_power_kw"])
        self.assertEqual(round(result["cheap_charge_grid_target_soc"]), result["inverter_tou_target_soc"])
        self.assertEqual([], coordinator.hass.services.calls)

    def test_expensive_bridge_slot_charges_only_until_later_cheaper_hour(self):
        now = datetime(2026, 10, 21, 0, 0, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        prices = [
            0.97, 1.00, 1.02, 1.04, 1.06, 1.08, 1.10, 1.12,
            1.05, 0.85, 0.60, 0.55, 0.65, 0.75, 0.85, 0.95,
        ]
        self.set_prices(coordinator, now, prices, prices)

        plan = coordinator._cheap_grid_charge_plan(
            BUY, prices[0], soc=20.0, target_soc=19.0,
            battery_capacity_kwh=15.0, reserve_ready_by_hour=16,
            minimum_soc=16.0, expected_net_load_w=500.0,
            hourly_profile={},
        )

        self.assertTrue(plan["charge_now"])
        self.assertTrue(plan["bridge_charge_only"])
        self.assertIn("11:00", plan["windows"])
        self.assertGreater(plan["grid_charge_target_soc"], 20.0)
        self.assertLess(plan["grid_charge_target_soc"], 95.0)

    def test_48_hour_trajectory_never_reaches_emergency_soc_or_buys_peak_energy(self):
        start = datetime(2026, 1, 10, 22, 0, tzinfo=WARSAW)
        coordinator = self.make_coordinator(start)
        buy = []
        for step in range(48):
            hour = (start + timedelta(hours=step)).hour
            buy.append(
                0.32 if hour in {0, 1, 2}
                else 1.60 if hour in {6, 7, 8, 17, 18, 19}
                else 0.75
            )
        self.set_prices(coordinator, start, buy, buy)
        profile = {f"{hour:02d}": {"avg_load_w": 650.0} for hour in range(24)}
        profile["03"] = {"avg_load_w": 5000.0}
        pv_kwh = {
            8: 0.5, 9: 1.5, 10: 2.5, 11: 3.0, 12: 3.0,
            13: 2.5, 14: 1.5, 15: 0.5,
        }
        for hour, energy_kwh in pv_kwh.items():
            profile[f"{hour:02d}"]["avg_pv_w"] = energy_kwh * 1000.0
        capacity = 30.0
        energy = capacity * 0.50
        emergency_energy = capacity * 0.16
        charged_prices: list[float] = []
        peak_import_kwh = 0.0

        for step in range(48):
            now = start + timedelta(hours=step)
            Clock.set(now)
            coordinator.hass.states.set(BUY, buy[step], {"today_prices": rows(start, buy)})
            soc = energy / capacity * 100.0
            plan = coordinator._cheap_grid_charge_plan(
                BUY, buy[step], soc=soc, target_soc=75.0,
                battery_capacity_kwh=capacity, reserve_ready_by_hour=3,
                minimum_soc=16.0, expected_net_load_w=650.0,
                hourly_profile=profile,
            )
            if plan["charge_now"]:
                added = min(15.0, capacity * 0.95 - energy)
                energy += max(0.0, added)
                charged_prices.append(buy[step])

            load = 5.0 if now.hour == 3 else 0.65
            net_use = max(0.0, load - pv_kwh.get(now.hour, 0.0))
            available = max(0.0, energy - emergency_energy)
            from_battery = min(available, net_use)
            energy -= from_battery
            grid_import = net_use - from_battery
            if buy[step] >= 1.50:
                peak_import_kwh += grid_import
            energy = min(capacity, energy + max(0.0, pv_kwh.get(now.hour, 0.0) - load))

            self.assertGreaterEqual(energy + 0.001, emergency_energy)

        self.assertTrue(charged_prices)
        self.assertTrue(all(price < 1.50 for price in charged_prices))
        self.assertLess(peak_import_kwh, 0.01)

    def test_profit_mode_waits_for_better_sale_price(self):
        now = datetime(2026, 6, 10, 6, 30, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        buy = [0.30] * 24
        sell = [0.80, 1.27] + [0.50] * 22
        self.set_prices(coordinator, now.replace(minute=0), buy, sell)

        plan = coordinator._profit_mode_plan(
            BUY, SELL, current_buy_price=0.30, current_sell_price=0.80,
            soc=70.0, battery_capacity_kwh=30.0, reserve_soc=35.0,
            pv_forecast_today_kwh=7.0, pv_produced_today_kwh=0.0,
            expected_daily_consumption_kwh=30.0, consumed_today_kwh=4.0,
            minimum_soc=16.0, pv_power_w=0.0, load_power_w=800.0,
            enabled=True,
        )

        self.assertFalse(plan["sell_now"])
        self.assertEqual("OCZEKIWANIE", plan["status"])
        self.assertEqual(1.27, plan["best_sell_price"])

    def test_profit_mode_sells_now_and_can_refill_from_good_pv(self):
        now = datetime(2026, 6, 10, 7, 30, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        buy = [0.35] * 24
        sell = [0.98] + [0.70] * 23
        self.set_prices(coordinator, now.replace(minute=0), buy, sell)

        plan = coordinator._profit_mode_plan(
            BUY, SELL, current_buy_price=0.35, current_sell_price=0.98,
            soc=65.0, battery_capacity_kwh=30.0, reserve_soc=40.0,
            pv_forecast_today_kwh=45.0, pv_produced_today_kwh=1.0,
            expected_daily_consumption_kwh=30.0, consumed_today_kwh=3.0,
            minimum_soc=16.0, pv_power_w=3500.0, load_power_w=700.0,
            enabled=True,
        )

        self.assertTrue(plan["forecast_refill_allowed"])
        self.assertTrue(plan["sell_now"])
        self.assertEqual(16.0, plan["reserve_soc"])

    def test_profit_mode_sells_high_and_plans_cheapest_grid_refill(self):
        now = datetime(2026, 11, 25, 17, 0, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        buy = [4.20, 2.10, 1.40, 0.82, 0.74, 0.88] + [1.20] * 18
        sell = [4.00] + [1.10] * 23
        self.set_prices(coordinator, now.replace(minute=0), buy, sell)

        plan = coordinator._profit_mode_plan(
            BUY, SELL, current_buy_price=4.20, current_sell_price=4.00,
            soc=92.0, battery_capacity_kwh=35.84, reserve_soc=50.0,
            pv_forecast_today_kwh=0.0, pv_produced_today_kwh=0.0,
            expected_daily_consumption_kwh=30.0, consumed_today_kwh=24.0,
            minimum_soc=16.0, pv_power_w=0.0, load_power_w=1000.0,
            enabled=True,
        )

        self.assertTrue(plan["grid_refill_allowed"])
        self.assertTrue(plan["current_good_grid_sale"])
        self.assertTrue(plan["sell_now"])
        self.assertEqual(16.0, plan["reserve_soc"])
        self.assertEqual(92.0, plan["recharge_target_soc"])
        self.assertGreater(plan["sale_energy_kwh"], 20.0)
        self.assertGreater(plan["expected_net_profit"], 50.0)

    def test_good_pv_does_not_sell_battery_before_best_price(self):
        now = datetime(2026, 6, 10, 7, 30, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        buy = [0.35] * 24
        sell = [0.98, 1.27] + [0.70] * 22
        self.set_prices(coordinator, now.replace(minute=0), buy, sell)

        plan = coordinator._profit_mode_plan(
            BUY, SELL, current_buy_price=0.35, current_sell_price=0.98,
            soc=96.0, battery_capacity_kwh=30.0, reserve_soc=40.0,
            pv_forecast_today_kwh=70.0, pv_produced_today_kwh=1.0,
            expected_daily_consumption_kwh=30.0, consumed_today_kwh=3.0,
            minimum_soc=16.0, pv_power_w=3500.0, load_power_w=700.0,
            enabled=True,
        )

        self.assertTrue(plan["forecast_refill_allowed"])
        self.assertFalse(plan["current_good_pv_sale"])
        self.assertFalse(plan["sell_now"])
        self.assertEqual("OCZEKIWANIE", plan["status"])
        self.assertEqual(1.27, plan["best_sell_price"])

    def test_evening_sale_waits_for_better_price_tomorrow_morning(self):
        now = datetime(2026, 10, 25, 20, 0, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        coordinator.hass.states.set(
            MODERN_PSTRYK_SELL_PRICE_SENSOR,
            0.72,
            {
                "All prices": rows(
                    now.replace(hour=20, minute=0),
                    [0.72, 0.68, 0.64, 0.61],
                )
            },
        )
        tomorrow = (now + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        tomorrow_prices = [0.60] * 7 + [1.01] + [0.70] * 16
        coordinator.hass.states.set(
            MODERN_PSTRYK_SELL_PRICE_SCHEDULE_SENSOR,
            0.72,
            {"prices_tomorrow": rows(tomorrow, tomorrow_prices)},
        )
        coordinator.hass.states.set(
            BUY,
            0.50,
            {"prices": rows(now.replace(minute=0), [0.50] * 24)},
        )

        entities = coordinator._price_entity_ids(
            CONF_SELL_PRICE_SENSOR,
            DEFAULT_PSTRYK_SELL_PRICE_SENSOR,
            DEFAULT_PSTRYK_SELL_PRICE_TOMORROW_SENSOR,
        )
        stats = coordinator._price_stats_from_entity(entities, 0.72)
        plan = coordinator._profit_mode_plan(
            BUY, entities, current_buy_price=0.50, current_sell_price=0.72,
            soc=80.0, battery_capacity_kwh=30.0, reserve_soc=45.0,
            pv_forecast_today_kwh=0.0, pv_produced_today_kwh=0.0,
            expected_daily_consumption_kwh=30.0, consumed_today_kwh=20.0,
            minimum_soc=16.0, pv_power_w=0.0, load_power_w=700.0,
            enabled=True,
        )

        self.assertEqual(
            [
                MODERN_PSTRYK_SELL_PRICE_SENSOR,
                MODERN_PSTRYK_SELL_PRICE_SCHEDULE_SENSOR,
            ],
            entities,
        )
        self.assertFalse(stats["sell_now_best_before_morning"])
        self.assertEqual(1.01, stats["best_sell_price_before_morning"])
        self.assertEqual("07:00", stats["best_sell_time_before_morning"])
        self.assertFalse(plan["sell_now"])
        self.assertEqual("OCZEKIWANIE", plan["status"])
        self.assertEqual(1.01, plan["best_sell_price"])

    def test_numbered_pstryk_instance_uses_matching_tomorrow_sensor(self):
        now = datetime(2026, 10, 25, 20, 0, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        current = f"{DEFAULT_PSTRYK_SELL_PRICE_SENSOR}_2"
        tomorrow = f"{DEFAULT_PSTRYK_SELL_PRICE_TOMORROW_SENSOR}_2"
        coordinator.entry.options[CONF_SELL_PRICE_SENSOR] = current
        coordinator.hass.states.set(
            current,
            0.72,
            {"today_prices": rows(now.replace(hour=20, minute=0), [0.72] * 4)},
        )
        tomorrow_start = (now + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        coordinator.hass.states.set(
            tomorrow,
            0.80,
            {"tomorrow_prices": rows(tomorrow_start, [0.60] * 7 + [1.01] + [0.70] * 16)},
        )

        entities = coordinator._price_entity_ids(
            CONF_SELL_PRICE_SENSOR,
            DEFAULT_PSTRYK_SELL_PRICE_SENSOR,
            DEFAULT_PSTRYK_SELL_PRICE_TOMORROW_SENSOR,
        )

        stats = coordinator._price_stats_from_entity(entities, 0.72)

        self.assertEqual([current, tomorrow], entities)
        self.assertFalse(stats["sell_now_best_before_morning"])
        self.assertEqual(1.01, stats["best_sell_price_before_morning"])
        self.assertEqual("07:00", stats["best_sell_time_before_morning"])

    def test_night_reserve_uses_today_forecast_after_midnight(self):
        coordinator = self.make_coordinator(datetime(2026, 10, 17, 3, 0, tzinfo=WARSAW))

        forecast, label = coordinator._reserve_pv_forecast(42.0, 7.0, 0.9, 3)

        self.assertAlmostEqual(37.8, forecast)
        self.assertEqual("dzisiaj", label)

        forecast, label = coordinator._reserve_pv_forecast(42.0, 7.0, 0.9, 20)

        self.assertAlmostEqual(6.3, forecast)
        self.assertEqual("jutro", label)

    def test_pv_surplus_is_sold_now_and_missing_target_is_charged_in_cheapest_later_hour(self):
        now = datetime(2026, 10, 17, 8, 20, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        prices = [
            0.80, 0.78, 0.75, 0.73, 0.76, 0.82, 0.95, 1.10,
            1.20, 1.05, 0.70, 0.25, 0.30, 0.45, 0.60, 0.75,
            0.90, 1.05, 1.15, 0.05,
        ]
        self.set_prices(coordinator, now.replace(hour=0, minute=0), prices, prices)

        plan = coordinator._pv_low_price_window_plan(
            SELL, current_sell_price=1.20, pv_forecast_today_kwh=30.0,
            battery_capacity_kwh=15.0, soc=51.0, pv_power_w=3188.0,
            load_power_w=1300.0, battery_trade_enabled=True,
            charge_target_soc=58.0, pv_produced_today_kwh=1.4,
        )

        self.assertTrue(plan["active"])
        self.assertTrue(plan["export_now"])
        self.assertFalse(plan["charge_now"])
        self.assertIn("11:00", plan["windows"])
        self.assertNotIn("19:00", plan["windows"])
        self.assertAlmostEqual(1.05, plan["missing_to_target_kwh"], places=2)
        self.assertAlmostEqual(1.12, plan["required_pv_input_kwh"], places=2)
        self.assertEqual(58.0, plan["target_soc"])

    def test_pv_target_is_not_deferred_when_forecast_cannot_cover_missing_energy(self):
        now = datetime(2026, 10, 17, 8, 20, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        prices = [0.80] * 8 + [1.20, 1.05, 0.70, 0.25, 0.30, 0.45, 0.60, 0.75]
        self.set_prices(coordinator, now.replace(hour=0, minute=0), prices, prices)

        plan = coordinator._pv_low_price_window_plan(
            SELL, current_sell_price=1.20, pv_forecast_today_kwh=10.0,
            battery_capacity_kwh=15.0, soc=51.0, pv_power_w=3188.0,
            load_power_w=1300.0, battery_trade_enabled=True,
            charge_target_soc=58.0, pv_produced_today_kwh=1.4,
        )

        self.assertFalse(plan["active"])
        self.assertFalse(plan["export_now"])
        self.assertEqual("NIEAKTYWNE", plan["status"])

    def test_grid_bought_energy_is_not_sold_below_its_real_cost(self):
        now = datetime(2026, 10, 17, 7, 0, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        buy = [0.97] + [0.60] * 23
        sell = [0.94] + [0.80] * 23
        self.set_prices(coordinator, now, buy, sell)

        plan = coordinator._profit_mode_plan(
            BUY, SELL, current_buy_price=0.97, current_sell_price=0.94,
            soc=95.0, battery_capacity_kwh=30.0, reserve_soc=35.0,
            pv_forecast_today_kwh=45.0, pv_produced_today_kwh=0.0,
            expected_daily_consumption_kwh=30.0, consumed_today_kwh=2.0,
            minimum_soc=16.0, pv_power_w=1500.0, load_power_w=500.0,
            enabled=True, stored_grid_charge_kwh=18.0,
            stored_grid_charge_cost_pln_per_kwh=0.97 / 0.94,
        )

        self.assertFalse(plan["profitable"])
        self.assertFalse(plan["sell_now"])
        self.assertGreater(plan["stored_energy_sale_floor"], 1.20)
        self.assertIn("Nie sprzedaję energii kupionej z sieci", plan["reason"])

    async def test_learning_remembers_grid_charge_cost_until_energy_is_used(self):
        now = datetime(2026, 10, 17, 3, 0, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        data = {
            "mode": "CHEAP_CHARGE", "soc": 50.0, "battery_capacity_kwh": 30.0,
            "load_power": 1000.0, "pv_power": 0.0,
            "grid_import_w": 11000.0, "grid_export_w": 0.0,
            "battery_charge_w": 10000.0, "battery_discharge_w": 0.0,
            "deye_self_power": 0.0, "buy_price": 0.97, "sell_price": 0.80,
            "pv_forecast_today": 42.0, "pv_forecast_tomorrow": 7.0,
        }

        result = await update_learning(coordinator, data)

        self.assertGreater(result["learn_stored_grid_charge_kwh"], 0.0)
        self.assertAlmostEqual(0.97 / 0.94, result["learn_stored_grid_charge_cost"], places=3)

        Clock.set(now + timedelta(minutes=15))
        data.update({
            "mode": "NORMAL", "soc": 45.0, "grid_import_w": 0.0,
            "battery_charge_w": 0.0, "battery_discharge_w": 5000.0,
        })
        result = await update_learning(coordinator, data)

        self.assertEqual(0.0, result["learn_stored_grid_charge_kwh"])

    async def test_confirmed_profitable_export_arms_and_completes_recharge(self):
        now = datetime(2026, 11, 25, 18, 0, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        data = {
            "mode": "SELL_BATTERY_HIGH_PRICE", "soc": 88.0,
            "battery_capacity_kwh": 35.84,
            "load_power": 1000.0, "pv_power": 0.0,
            "grid_import_w": 0.0, "grid_export_w": 9000.0,
            "battery_charge_w": 0.0, "battery_discharge_w": 10000.0,
            "deye_self_power": 0.0, "buy_price": 4.20, "sell_price": 4.00,
            "pv_forecast_today": 0.0, "pv_forecast_tomorrow": 5.0,
            "profit_mode_grid_refill_allowed": "ON",
            "profit_mode_recharge_target_soc": 92.0,
            "profit_mode_max_repurchase_price": 3.40,
        }

        result = await update_learning(coordinator, data)

        self.assertEqual("ON", result["profit_recharge_pending"])
        self.assertEqual(92.0, result["profit_recharge_target_soc"])
        self.assertEqual(3.40, result["profit_recharge_max_buy_price"])

        Clock.set(now + timedelta(minutes=15))
        data.update({
            "mode": "NORMAL", "soc": 92.0,
            "grid_export_w": 0.0, "battery_discharge_w": 0.0,
            "grid_import_w": 0.0, "battery_charge_w": 0.0,
        })
        result = await update_learning(coordinator, data)

        self.assertEqual("OFF", result["profit_recharge_pending"])
        self.assertEqual(0.0, result["profit_recharge_target_soc"])

    async def test_monthly_full_charge_is_persisted_and_not_repeated(self):
        now = datetime(2026, 11, 3, 2, 0, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)

        class RecordingStore:
            def __init__(self):
                self.saved: list[dict] = []

            async def async_save(self, data):
                self.saved.append(dict(data))

        store = RecordingStore()
        coordinator._homeon_learning_store = store
        coordinator._homeon_learning_loaded = True
        coordinator._homeon_learning = {}

        waiting = await monthly_full_charge_state(coordinator, 62.0, True)
        self.assertTrue(waiting["due"])
        self.assertEqual("OCZEKIWANIE", waiting["status"])

        completed = await monthly_full_charge_state(coordinator, 100.0, True)
        self.assertFalse(completed["due"])
        self.assertTrue(completed["completed_now"])
        self.assertEqual("2026-11", completed["completed_month"])
        self.assertEqual(1, len(store.saved))

        repeated = await monthly_full_charge_state(coordinator, 60.0, True)
        self.assertFalse(repeated["due"])
        self.assertEqual("ZAKOŃCZONE", repeated["status"])
        self.assertEqual(1, len(store.saved))

        Clock.set(datetime(2026, 12, 1, 2, 0, tzinfo=WARSAW))
        next_month = await monthly_full_charge_state(coordinator, 60.0, True)
        self.assertTrue(next_month["due"])
        self.assertEqual("2026-12", next_month["month"])

    async def test_manager_selects_monthly_full_charge_in_cheapest_current_hour(self):
        now = datetime(2026, 11, 3, 2, 5, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now, runtime={"inverter_control": False})
        coordinator.entry.data.update({
            "soc_sensor": "sensor.test_soc",
            "battery_power_sensor": "sensor.test_battery_power",
            "pv_power_sensor": "sensor.test_pv_power",
            "load_power_sensor": "sensor.test_load_power",
            "grid_power_sensor": "sensor.test_grid_power",
            "buy_price_sensor": BUY,
            "sell_price_sensor": SELL,
            "pv_forecast_today_sensor": "sensor.test_pv_today",
            "pv_forecast_tomorrow_sensor": "sensor.test_pv_tomorrow",
        })
        states = coordinator.hass.states
        states.set("sensor.test_soc", "60")
        states.set("sensor.test_battery_power", "0")
        states.set("sensor.test_pv_power", "0")
        states.set("sensor.test_load_power", "500")
        states.set("sensor.test_grid_power", "500")
        states.set("sensor.test_pv_today", "2")
        states.set("sensor.test_pv_tomorrow", "2")
        self.set_prices(
            coordinator,
            now.replace(minute=0),
            [0.10, 0.80, 0.90, 1.00, 1.10],
            [0.40, 0.40, 0.40, 0.40, 0.40],
        )

        result = await coordinator._async_update_data()

        self.assertEqual("MONTHLY_FULL_CHARGE", result["mode"])
        self.assertEqual("ŁADOWANIE Z SIECI", result["monthly_full_charge_status"])
        self.assertEqual(100.0, result["monthly_full_charge_target_soc"])
        self.assertIn("02:00", result["monthly_full_charge_windows"])

        coordinator.entry.options[CONF_BATTERY_VOLTAGE_SENSOR] = "sensor.test_battery_voltage"
        states.set("sensor.test_battery_voltage", "42.0", {"unit_of_measurement": "V"})
        low_voltage_result = await coordinator._async_update_data()
        self.assertEqual("BATTERY_VOLTAGE_LOW", low_voltage_result["mode"])
        self.assertEqual("ON", low_voltage_result["battery_voltage_low_lock"])

        states.set("sensor.test_battery_voltage", "58.0", {"unit_of_measurement": "V"})
        high_voltage_result = await coordinator._async_update_data()
        self.assertEqual("BATTERY_VOLTAGE_HIGH", high_voltage_result["mode"])
        self.assertEqual("ON", high_voltage_result["battery_voltage_high_lock"])

    async def test_daily_finance_uses_matching_pstryk_instance_as_source_of_truth(self):
        now = datetime(2026, 10, 27, 8, 0, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        states = coordinator.hass.states

        # A different installation exists without a suffix and must be ignored.
        states.set("sensor.pstryk_aio_dzienne_koszty_zuzycia_energii", "99.00")
        states.set("sensor.pstryk_aio_dzienna_wartosc_produkcji_energii", "88.00")
        states.set("sensor.pstryk_aio_dzienne_zuzycie_energii_kwh", "77.00")
        states.set("sensor.pstryk_aio_dzienna_produkcja_energii_kwh", "66.00")

        states.set("sensor.pstryk_aio_dzienne_koszty_zuzycia_energii_2", "4.51")
        states.set("sensor.pstryk_aio_dzienna_wartosc_produkcji_energii_2", "2.35")
        states.set("sensor.pstryk_aio_dzienne_zuzycie_energii_kwh_2", "3.25")
        states.set("sensor.pstryk_aio_dzienna_produkcja_energii_kwh_2", "1.75")

        data = {
            "mode": "NORMAL", "soc": 50.0, "battery_capacity_kwh": 30.0,
            "load_power": 1000.0, "pv_power": 0.0,
            "grid_import_w": 1000.0, "grid_export_w": 0.0,
            "battery_charge_w": 0.0, "battery_discharge_w": 0.0,
            "deye_self_power": 0.0, "buy_price": 1.35, "sell_price": 0.80,
            "pv_forecast_today": 7.0, "pv_forecast_tomorrow": 10.0,
            "buy_price_source_entity": "sensor.pstryk_aio_obecna_cena_zakupu_pradu_2",
            "sell_price_source_entity": "sensor.pstryk_aio_obecna_cena_sprzedazy_pradu_2",
        }

        result = await update_learning(coordinator, data)

        self.assertEqual(4.51, result["learn_daily_purchase_cost_pln"])
        self.assertEqual(2.35, result["learn_daily_sale_value_pln"])
        self.assertEqual(3.25, result["learn_daily_grid_import_kwh"])
        self.assertEqual(1.75, result["learn_daily_grid_export_kwh"])

        # A later Pstryk update replaces the totals instead of adding CT values
        # on top and counting the same energy twice.
        states.set("sensor.pstryk_aio_dzienne_koszty_zuzycia_energii_2", "4.80")
        states.set("sensor.pstryk_aio_dzienne_zuzycie_energii_kwh_2", "3.40")
        Clock.set(now + timedelta(minutes=15))
        result = await update_learning(coordinator, data)

        self.assertEqual(4.80, result["learn_daily_purchase_cost_pln"])
        self.assertEqual(3.40, result["learn_daily_grid_import_kwh"])

    def configure_deye(self, coordinator):
        states = coordinator.hass.states
        states.set("select.inverter_work_mode", "Export First", {"options": ["Export First", "Zero Export To CT"]})
        states.set("switch.inverter_battery_grid_charging", "off")
        states.set("switch.inverter_export_surplus", "on")
        states.set("number.inverter_battery_max_charging_current", "80")
        states.set("number.inverter_battery_max_discharging_current", "5")
        states.set("time.inverter_program_1_time", "23:59")
        states.set("select.inverter_program_1_charging", "Grid", {"options": ["Grid", "No Grid"]})
        states.set("number.inverter_program_1_soc", "43")

    def configure_six_deye_tou_slots(self, coordinator):
        self.configure_deye(coordinator)
        starts = ("00:00", "02:00", "05:00", "08:00", "12:00", "18:00")
        for slot, start in enumerate(starts, start=1):
            coordinator.hass.states.set(f"time.inverter_program_{slot}_time", start)
            coordinator.hass.states.set(
                f"select.inverter_program_{slot}_charging",
                "Grid",
                {"options": ["Grid", "No Grid"]},
            )
            coordinator.hass.states.set(f"number.inverter_program_{slot}_soc", "43")

    def configure_solarman_tou_slots(self, coordinator, *, use_timer: str = "on"):
        self.configure_deye(coordinator)
        coordinator.hass.states.values.pop("switch.inverter_battery_grid_charging", None)
        coordinator.hass.states.set("switch.ss_grid_charge_enabled", "off")
        starts = ("1:00", "5:00", "9:00", "13:00", "17:00", "21:00")
        time_options = (
            ("21:00", "23:45", "0:00", "1:00", "3:00", "5:00"),
            ("1:00", "3:00", "5:00", "7:00", "9:00"),
            ("5:00", "7:00", "9:00", "11:00", "13:00"),
            ("9:00", "11:00", "13:00", "15:00", "17:00"),
            ("13:00", "15:00", "17:00", "19:00", "21:00"),
            ("17:00", "19:00", "21:00", "23:45", "0:00", "1:00"),
        )
        charge_options = [
            "No Grid or Gen",
            "Allow Grid",
            "Allow Gen",
            "Allow Grid & Gen",
        ]
        for slot, start in enumerate(starts, start=1):
            coordinator.hass.states.set(
                f"select.ss_prog{slot}_time",
                start,
                {"options": list(time_options[slot - 1])},
            )
            coordinator.hass.states.set(
                f"select.ss_prog{slot}_charge",
                "No Grid or Gen",
                {"options": charge_options},
            )
            coordinator.hass.states.set(f"number.ss_prog{slot}_capacity", str(10 + slot))
        coordinator.hass.states.set("switch.ss_use_timer", use_timer)

    def configure_huawei_ac(self, *, metered=False, dry_run=False, buy=0.70, soc=42):
        now = datetime(2026, 6, 15, 11, 0, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now, runtime={
            "dry_run": dry_run, "battery_capacity_kwh": 18.6,
            "monthly_full_charge": False, "battery_trade": False, "profit_mode": False,
        })
        coordinator.entry.data.update({
            "soc_sensor": "sensor.test_soc", "battery_power_sensor": "sensor.test_battery_power",
            "battery_voltage_sensor": "sensor.test_battery_voltage",
            "pv_power_sensor": "sensor.test_pv_power", "load_power_sensor": "sensor.test_load_power",
            "grid_power_sensor": "sensor.test_grid_power", "grid_connection_sensor": "binary_sensor.test_grid",
            "buy_price_sensor": BUY, "sell_price_sensor": SELL,
            "night_consumption_kwh": 2.0, "huawei_ac_enabled": True, "huawei_ac_max_current_a": 25,
            "huawei_ac_grid_meter_confirmed": metered,
        })
        self.configure_solarman_tou_slots(coordinator)
        states = coordinator.hass.states
        states.set("sun.sun", "above_horizon")
        states.set("binary_sensor.test_grid", "on")
        states.set("sensor.test_soc", soc)
        states.set("sensor.test_battery_voltage", 50, {"unit_of_measurement": "V"})
        for key, value in {"battery_power": 0, "pv_power": 0, "load_power": 200, "grid_power": 200}.items():
            states.set(f"sensor.test_{key}", value, {"unit_of_measurement": "W"})
        states.set("sensor.inwerter_moc_czynna", 2.5, {"unit_of_measurement": "kW"})
        states.set("sensor.huawei_nadwyzka_ac_szacowana", 2400, {"unit_of_measurement": "W"})
        states.set("number.inverter_battery_max_charging_current", 80, {"min": 0, "max": 80, "step": 1})
        self.set_prices(coordinator, now, [buy] * 13, [0.42] * 13)
        return coordinator

    async def test_pro_grid_hacs_pilot_normalizes_units_rejects_stale_and_does_not_control(self):
        c = self.configure_huawei_ac(dry_run=True)
        c.entry.data.update({
            "huawei_ac_enabled": False, "pro_grid_source": "deye_sum",
            "pro_deye_import_positive": ["sensor.deye_a"],
            "pro_deye_export_positive": ["sensor.deye_b"],
        })
        s = c.hass.states
        s.set("sensor.deye_a", 1.8, {"unit_of_measurement": "kW"})
        s.set("sensor.deye_b", 600, {"unit_of_measurement": "W"})
        data = await c._async_update_data()
        self.assertEqual(1200, data["pro_grid_net_w"])
        self.assertEqual(200, data["grid_power"])  # Original one-Deye input.
        original_services = data["inverter_deye_plan"]
        c.entry.data["pro_grid_source"] = "off"
        disabled = await c._async_update_data()
        self.assertEqual(original_services, disabled["inverter_deye_plan"])
        c.entry.data["pro_grid_source"] = "deye_sum"
        Clock.set(Clock.now() + timedelta(seconds=121))
        s.set("sensor.deye_a", 1.8, {"unit_of_measurement": "kW"})
        stale = await c._async_update_data()
        self.assertIsNone(stale["pro_grid_net_w"])
        self.assertIn("sensor.deye_b", stale["pro_grid_reason"])
        self.assertEqual([], c.hass.services.calls)

    async def test_huawei_night_zero_and_missing_daytime_data_are_distinct(self):
        c = self.configure_huawei_ac()
        states = c.hass.states
        states.set("sensor.inwerter_moc_czynna", "unavailable")
        day = await c._async_update_data()
        self.assertIn("Brak świeżego odczytu", day["huawei_ac_reason"])
        self.assertIsNone(day["huawei_ac_power_w"])
        self.assertNotEqual("HUAWEI_AC_CHARGE", day["mode"])
        Clock.set(Clock.now().replace(hour=22))
        states.set("sun.sun", "below_horizon")
        night = await c._async_update_data()
        self.assertEqual(0.0, night["huawei_ac_power_w"])
        self.assertEqual(0.0, night["huawei_ac_surplus_w"])
        self.assertEqual(0.0, night["huawei_ac_target_current_a"])
        self.assertIn("Noc", night["huawei_ac_reason"])
        self.assertEqual("off", states.get("switch.ss_grid_charge_enabled").state)

    async def test_huawei_estimate_caps_current_and_arms_only_after_readback(self):
        c = self.configure_huawei_ac()
        states = c.hass.states
        first = await c._async_update_data()
        self.assertEqual("HUAWEI_AC_CHARGE", first["mode"])
        self.assertEqual(2500, first["huawei_ac_power_w"])
        self.assertEqual(2400, first["huawei_ac_surplus_w"])
        self.assertEqual(25, first["huawei_ac_target_current_a"])
        self.assertIn("szacunkowe", first["huawei_ac_reason"])
        self.assertIsNone(first["huawei_ac_import_w"])
        self.assertIsNone(first["huawei_ac_export_w"])
        self.assertEqual("off", states.get("switch.ss_grid_charge_enabled").state)
        self.assertEqual("Allow Grid", states.get("select.ss_prog3_charge").state)
        self.assertEqual("25.0", states.get("number.inverter_battery_max_charging_current").state)
        await c._async_update_data()
        self.assertEqual("on", states.get("switch.ss_grid_charge_enabled").state)
        states.set("sensor.inwerter_moc_czynna", 800, {"unit_of_measurement": "W"})
        lower = await c._async_update_data()
        self.assertEqual(12, lower["huawei_ac_target_current_a"])
        self.assertEqual("12.0", states.get("number.inverter_battery_max_charging_current").state)
        states.set("sensor.inwerter_moc_czynna", 100, {"unit_of_measurement": "W"})
        stopped = await c._async_update_data()
        self.assertNotEqual("HUAWEI_AC_CHARGE", stopped["mode"])
        self.assertEqual("off", states.get("switch.ss_grid_charge_enabled").state)
        self.assertEqual("12.0", states.get("number.inverter_battery_max_charging_current").state)
        await c._async_update_data()
        self.assertEqual("80.0", states.get("number.inverter_battery_max_charging_current").state)

    async def test_huawei_confirmed_meter_limits_import_and_fast_reduction(self):
        c = self.configure_huawei_ac(metered=True)
        states = c.hass.states
        states.set("sensor.test_grid_power", -1000, {"unit_of_measurement": "W"})
        first = await c._async_update_data()
        self.assertEqual(17, first["huawei_ac_target_current_a"])
        self.assertEqual(1000, first["huawei_ac_export_w"])
        await c._async_update_data()
        self.assertEqual("on", states.get("switch.ss_grid_charge_enabled").state)
        c.hass.data[DOMAIN][c.entry.entry_id]["deye_min_command_interval_seconds"] = 120
        Clock.set(Clock.now() + timedelta(seconds=30))
        states.set("sensor.test_battery_power", -850, {"unit_of_measurement": "W"})
        states.set("sensor.test_grid_power", 450, {"unit_of_measurement": "W"})
        lower = await c._async_update_data()
        self.assertEqual(450, lower["huawei_ac_import_w"])
        self.assertEqual(8, lower["huawei_ac_target_current_a"])
        self.assertEqual("8.0", states.get("number.inverter_battery_max_charging_current").state)
        states.set("sensor.test_battery_power", -350, {"unit_of_measurement": "W"})
        states.set("sensor.test_grid_power", 480, {"unit_of_measurement": "W"})
        stop = await c._async_update_data()
        self.assertEqual(0, stop["huawei_ac_target_current_a"])
        self.assertEqual("off", states.get("switch.ss_grid_charge_enabled").state)

    async def test_huawei_does_not_infer_verified_meter_even_when_reading_exists(self):
        c = self.configure_huawei_ac(dry_run=True)
        c.hass.states.set("sensor.test_grid_power", -3800, {"unit_of_measurement": "W"})
        result = await c._async_update_data()
        self.assertEqual("DRY-RUN", result["huawei_ac_status"])
        self.assertEqual([], c.hass.services.calls)
        self.assertIsNone(result["huawei_ac_import_w"])
        self.assertIsNone(result["huawei_ac_export_w"])
        self.assertIn("SZACUNKOWY", result["huawei_ac_meter_status"])

    async def test_huawei_stale_confirmed_grid_measurement_does_not_fall_back_to_estimate(self):
        c = self.configure_huawei_ac(metered=True)
        Clock.set(Clock.now() + timedelta(seconds=121))
        result = await c._async_update_data()
        self.assertIn("nieaktualny", result["huawei_ac_reason"])
        self.assertIsNone(result["huawei_ac_import_w"])
        self.assertNotEqual("HUAWEI_AC_CHARGE", result["mode"])

    async def test_huawei_missing_required_base_grid_sensor_preserves_safe_mode(self):
        c = self.configure_huawei_ac()
        c.hass.states.values.pop("sensor.test_grid_power")
        result = await c._async_update_data()
        self.assertEqual("SAFE_MODE", result["mode"])
        self.assertEqual(0, result["huawei_ac_target_current_a"])
        self.assertIsNone(result["huawei_ac_import_w"])
        self.assertIsNone(result["huawei_ac_export_w"])
        self.assertEqual("off", c.hass.states.get("switch.ss_grid_charge_enabled").state)

    async def test_huawei_yields_to_full_battery_low_soc_offgrid_and_voltage_protection(self):
        for changed, expected_mode in (
            ({"test_soc": 100}, None),
            ({"test_soc": 15}, "CHEAP_CHARGE"),
            ({"test_soc": 8}, "EMERGENCY_RESERVE"),
            ({"test_battery_voltage": 59}, "BATTERY_VOLTAGE_HIGH"),
            ({"test_battery_voltage": 42}, "BATTERY_VOLTAGE_LOW"),
            ({"grid": "off"}, "OFF_GRID"),
        ):
            with self.subTest(changed=changed):
                c = self.configure_huawei_ac()
                for key, value in changed.items():
                    if key == "grid":
                        c.hass.states.set("binary_sensor.test_grid", value)
                    else:
                        c.hass.states.set(f"sensor.{key}", value)
                result = await c._async_update_data()
                self.assertEqual(0.0, result["huawei_ac_target_current_a"])
                self.assertNotEqual("HUAWEI_AC_CHARGE", result["mode"])
                if expected_mode:
                    self.assertEqual(expected_mode, result["mode"])
                if expected_mode in (None, "OFF_GRID", "BATTERY_VOLTAGE_HIGH"):
                    self.assertEqual("off", c.hass.states.get("switch.ss_grid_charge_enabled").state)

    async def test_huawei_yields_to_cheap_and_monthly_charge_even_when_already_active(self):
        c = self.configure_huawei_ac()
        await c._async_update_data()
        await c._async_update_data()
        self.assertEqual("on", c.hass.states.get("switch.ss_grid_charge_enabled").state)
        c.hass.states.set(BUY, 0.20, {"today_prices": rows(Clock.now(), [0.20])})
        cheap = await c._async_update_data()
        self.assertEqual("CHEAP_CHARGE", cheap["mode"])
        self.assertIn("CHEAP_CHARGE", cheap["huawei_ac_reason"])
        self.assertEqual("80.0", c.hass.states.get("number.inverter_battery_max_charging_current").state)
        c.hass.data[DOMAIN][c.entry.entry_id]["monthly_full_charge"] = True
        c.hass.states.set(BUY, 0.15, {"today_prices": rows(Clock.now(), [0.15] + [1.50] * 18)})
        monthly = await c._async_update_data()
        self.assertEqual("MONTHLY_FULL_CHARGE", monthly["mode"])
        self.assertEqual(100, monthly["inverter_tou_target_soc"])
        self.assertEqual(0.0, monthly["huawei_ac_target_current_a"])

    async def test_huawei_requires_valid_tou_and_never_rounds_up_to_deye_minimum(self):
        c = self.configure_huawei_ac()
        states = c.hass.states
        states.set("number.inverter_battery_max_charging_current", 10, {"min": 10, "max": 80, "step": 1})
        states.set("sensor.inwerter_moc_czynna", 200, {"unit_of_measurement": "W"})
        result = await c._async_update_data()
        self.assertIn("najniższy", result["huawei_ac_reason"])
        self.assertEqual("off", states.get("switch.ss_grid_charge_enabled").state)
        states.set("sensor.inwerter_moc_czynna", 2500, {"unit_of_measurement": "W"})
        states.set("select.ss_prog3_charge", "unavailable")
        result = await c._async_update_data()
        self.assertIn(" Time of Use", result["huawei_ac_reason"])
        self.assertEqual("off", states.get("switch.ss_grid_charge_enabled").state)

    async def test_huawei_stops_when_its_reading_disappears_even_during_command_cooldown(self):
        c = self.configure_huawei_ac()
        await c._async_update_data()
        await c._async_update_data()
        self.assertEqual("on", c.hass.states.get("switch.ss_grid_charge_enabled").state)
        c.hass.data[DOMAIN][c.entry.entry_id]["deye_min_command_interval_seconds"] = 120
        Clock.set(Clock.now() + timedelta(seconds=30))
        c.hass.states.set("sensor.inwerter_moc_czynna", "unavailable")
        result = await c._async_update_data()
        self.assertEqual("off", c.hass.states.get("switch.ss_grid_charge_enabled").state)
        self.assertEqual("25.0", c.hass.states.get("number.inverter_battery_max_charging_current").state)
        self.assertEqual(0, result["huawei_ac_target_current_a"])

    def test_battery_low_voltage_lock_has_recovery_hysteresis(self):
        coordinator = self.make_coordinator(datetime(2026, 11, 26, 2, 0, tzinfo=WARSAW))
        coordinator.entry.options[CONF_BATTERY_VOLTAGE_SENSOR] = "sensor.test_battery_voltage"
        coordinator.hass.states.set("sensor.test_battery_voltage", "42.0", {"unit_of_measurement": "V"})

        low = coordinator._battery_voltage_state()
        self.assertTrue(low["available"])
        self.assertTrue(low["low_lock"])
        self.assertEqual("NISKIE NAPIĘCIE", low["status"])

        coordinator.hass.states.set("sensor.test_battery_voltage", "44.0", {"unit_of_measurement": "V"})
        still_locked = coordinator._battery_voltage_state()
        self.assertTrue(still_locked["low_lock"])

        coordinator.hass.states.set("sensor.test_battery_voltage", "47.0", {"unit_of_measurement": "V"})
        recovered = coordinator._battery_voltage_state()
        self.assertFalse(recovered["low_lock"])
        self.assertEqual("OK", recovered["status"])

    def test_battery_high_voltage_lock_has_recovery_hysteresis(self):
        coordinator = self.make_coordinator(datetime(2026, 11, 26, 12, 0, tzinfo=WARSAW))
        coordinator.hass.states.set("sensor.inverter_battery_voltage", "58.0", {"unit_of_measurement": "V"})

        high = coordinator._battery_voltage_state()
        self.assertTrue(high["high_lock"])
        self.assertEqual("WYSOKIE NAPIĘCIE", high["status"])

        coordinator.hass.states.set("sensor.inverter_battery_voltage", "56.0", {"unit_of_measurement": "V"})
        still_locked = coordinator._battery_voltage_state()
        self.assertTrue(still_locked["high_lock"])

        coordinator.hass.states.set("sensor.inverter_battery_voltage", "55.0", {"unit_of_measurement": "V"})
        recovered = coordinator._battery_voltage_state()
        self.assertFalse(recovered["high_lock"])
        self.assertEqual("OK", recovered["status"])

    def test_hv_voltage_does_not_use_lv_thresholds_without_configuration(self):
        coordinator = self.make_coordinator(datetime(2026, 11, 26, 12, 0, tzinfo=WARSAW))
        coordinator.hass.states.set("sensor.inverter_battery_voltage", "400.0", {"unit_of_measurement": "V"})

        result = coordinator._battery_voltage_state()

        self.assertFalse(result["available"])
        self.assertFalse(result["high_lock"])
        self.assertEqual("WYMAGA KONFIGURACJI", result["status"])

    async def test_tou_updates_current_period_not_next_future_period(self):
        """Deye program times are period starts, not the preceding period ends."""
        now = datetime(2026, 10, 16, 3, 30, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        self.configure_six_deye_tou_slots(coordinator)
        data = {
            "mode": "NORMAL", "soc": 48.0, "min_soc": 16.0,
            "night_self_use_active": True, "self_use_reserve_soc": 48.0,
            "discharge_target_soc": 75.0, "sell_price": 1.35,
            "pv_power": 0.0, "load_power": 1167.0,
            "economic_pv_export_opportunity": "OFF", "plan_safe_to_sell_kwh": 0.0,
        }

        result = await coordinator._async_apply_inverter_control(data)

        self.assertEqual(2, result["inverter_tou_active_slot"])
        self.assertEqual("No Grid", coordinator.hass.states.get("select.inverter_program_2_charging").state)
        self.assertEqual("16.0", coordinator.hass.states.get("number.inverter_program_2_soc").state)
        self.assertEqual("Grid", coordinator.hass.states.get("select.inverter_program_3_charging").state)
        self.assertEqual("43", coordinator.hass.states.get("number.inverter_program_3_soc").state)

    async def test_tou_last_period_remains_active_until_midnight(self):
        now = datetime(2026, 10, 16, 23, 30, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        self.configure_six_deye_tou_slots(coordinator)
        data = {
            "mode": "NORMAL", "soc": 48.0, "min_soc": 16.0,
            "night_self_use_active": True, "self_use_reserve_soc": 48.0,
            "discharge_target_soc": 75.0, "sell_price": 1.35,
            "pv_power": 0.0, "load_power": 1167.0,
            "economic_pv_export_opportunity": "OFF", "plan_safe_to_sell_kwh": 0.0,
        }

        result = await coordinator._async_apply_inverter_control(data)

        self.assertEqual(6, result["inverter_tou_active_slot"])
        self.assertEqual("No Grid", coordinator.hass.states.get("select.inverter_program_6_charging").state)
        self.assertEqual("16.0", coordinator.hass.states.get("number.inverter_program_6_soc").state)
        self.assertEqual("Grid", coordinator.hass.states.get("select.inverter_program_1_charging").state)
        self.assertEqual("43", coordinator.hass.states.get("number.inverter_program_1_soc").state)

    async def test_solarman_profile_is_read_even_when_control_is_disabled(self):
        now = datetime(2026, 11, 26, 0, 30, tzinfo=WARSAW)
        coordinator = self.make_coordinator(
            now,
            runtime={"inverter_control": False, "dry_run": True},
        )
        self.configure_solarman_tou_slots(coordinator)

        result = await coordinator._async_apply_inverter_control(
            {"mode": "NORMAL", "soc": 41.0, "min_soc": 15.0}
        )

        self.assertEqual("SOLARMAN SS", result["inverter_tou_profile"])
        self.assertEqual(6, result["inverter_tou_active_slot"])
        self.assertEqual("21:00", result["inverter_tou_active_start"])
        self.assertEqual("select.ss_prog6_time", result["inverter_tou_time_entity"])
        self.assertEqual("select.ss_prog6_charge", result["inverter_tou_charging_entity"])
        self.assertEqual("number.ss_prog6_capacity", result["inverter_tou_soc_entity"])
        self.assertEqual(16.0, result["inverter_tou_current_soc"])
        self.assertEqual(16.0, result["inverter_tou_target_soc"])
        self.assertEqual("on", result["inverter_tou_use_timer_state"])

    async def test_native_deye_timer_calendar_is_reported_but_not_changed(self):
        coordinator = self.make_coordinator(datetime(2027, 1, 1, 18, 30, tzinfo=WARSAW))
        self.configure_six_deye_tou_slots(coordinator)
        states = coordinator.hass.states
        states.set("select.inverter_time_of_use", "Week", {"options": ["Week", "Monday", "Disabled"]})
        states.set("select.inverter_2_time_of_use", "Disabled", {"options": ["Week", "Disabled"]})

        result = await coordinator._async_apply_inverter_control(
            {"mode": "HOME_BATTERY_PRIORITY", "soc": 65.0, "min_soc": 16.0}
        )

        self.assertEqual("select.inverter_time_of_use", result["inverter_tou_use_timer_entity"])
        self.assertEqual("Week", result["inverter_tou_use_timer_state"])
        self.assertEqual(6, result["inverter_tou_active_slot"])
        self.assertEqual("No Grid", states.get("select.inverter_program_6_charging").state)
        self.assertEqual("Week", states.get("select.inverter_time_of_use").state)
        self.assertEqual("Disabled", states.get("select.inverter_2_time_of_use").state)
        self.assertTrue(
            all("time_of_use" not in cmd["entity_id"] for _, _, cmd in coordinator.hass.services.calls)
        )

    async def test_load_dry_run_uses_the_same_mode_in_description_and_plan(self):
        coordinator = self.make_coordinator(
            datetime(2027, 1, 1, 18, 30, tzinfo=WARSAW), runtime={"dry_run": True}
        )
        self.configure_six_deye_tou_slots(coordinator)
        coordinator.hass.states.set(
            "select.inverter_work_mode", "Export First",
            {"options": ["Export First", "Zero Export To CT", "Zero Export To Load"]},
        )

        result = await coordinator._async_apply_inverter_control(
            {"mode": "HOME_BATTERY_PRIORITY", "soc": 65.0, "min_soc": 16.0, "installation_type": "load"}
        )

        self.assertEqual("Zero Export To Load", result["inverter_work_mode_target"])
        self.assertIn("Zero Export To Load", result["inverter_control_action"])
        self.assertNotIn("Zero Export To CT", result["inverter_control_action"])
        self.assertIn("select.inverter_work_mode: Zero Export To Load", result["inverter_deye_plan"])
        self.assertEqual([], coordinator.hass.services.calls)

    async def test_solarman_grid_charge_uses_active_slot_and_enables_timer(self):
        now = datetime(2026, 11, 26, 3, 30, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        self.configure_solarman_tou_slots(coordinator, use_timer="off")
        data = {
            "mode": "CHEAP_CHARGE", "soc": 25.0, "min_soc": 16.0,
            "night_self_use_active": True, "self_use_reserve_soc": 35.0,
            "discharge_target_soc": 35.0, "charge_target_soc": 75.0,
            "cheap_charge_grid_target_soc": 75.0, "sell_price": 0.40,
            "pv_power": 0.0, "load_power": 500.0,
            "economic_pv_export_opportunity": "OFF", "plan_safe_to_sell_kwh": 0.0,
        }

        result = await coordinator._async_apply_inverter_control(data)

        self.assertEqual("SOLARMAN SS", result["inverter_tou_profile"])
        self.assertEqual(1, result["inverter_tou_active_slot"])
        self.assertEqual("on", coordinator.hass.states.get("switch.ss_use_timer").state)
        self.assertEqual("on", coordinator.hass.states.get("switch.ss_grid_charge_enabled").state)
        self.assertEqual(
            "switch.ss_grid_charge_enabled",
            result["inverter_entity_grid_charging"],
        )
        self.assertEqual("Allow Grid", coordinator.hass.states.get("select.ss_prog1_charge").state)
        self.assertEqual("75.0", coordinator.hass.states.get("number.ss_prog1_capacity").state)
        self.assertEqual("No Grid or Gen", coordinator.hass.states.get("select.ss_prog2_charge").state)

    async def test_solarman_dry_run_reports_commands_without_writing(self):
        now = datetime(2026, 11, 26, 6, 30, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now, runtime={"dry_run": True})
        self.configure_solarman_tou_slots(coordinator, use_timer="off")
        data = {
            "mode": "CHEAP_CHARGE", "soc": 25.0, "min_soc": 16.0,
            "night_self_use_active": True, "self_use_reserve_soc": 35.0,
            "discharge_target_soc": 35.0, "charge_target_soc": 75.0,
            "cheap_charge_grid_target_soc": 75.0, "sell_price": 0.40,
            "pv_power": 0.0, "load_power": 500.0,
            "economic_pv_export_opportunity": "OFF", "plan_safe_to_sell_kwh": 0.0,
        }

        result = await coordinator._async_apply_inverter_control(data)

        self.assertEqual(2, result["inverter_tou_active_slot"])
        self.assertEqual(75.0, result["inverter_tou_target_soc"])
        self.assertEqual("off", coordinator.hass.states.get("switch.ss_use_timer").state)
        self.assertEqual("No Grid or Gen", coordinator.hass.states.get("select.ss_prog2_charge").state)
        self.assertEqual("12", coordinator.hass.states.get("number.ss_prog2_capacity").state)
        self.assertIn("switch.ss_use_timer", result["inverter_deye_changes"])
        self.assertIn("select.ss_prog2_charge", result["inverter_deye_changes"])

    async def test_cheap_charge_is_written_to_the_current_tou_period(self):
        now = datetime(2026, 10, 16, 3, 30, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        self.configure_six_deye_tou_slots(coordinator)
        coordinator.hass.states.set("select.inverter_program_2_charging", "No Grid", {"options": ["Grid", "No Grid"]})
        coordinator.hass.states.set("number.inverter_program_2_soc", "16")
        data = {
            "mode": "CHEAP_CHARGE", "soc": 25.0, "min_soc": 16.0,
            "night_self_use_active": True, "self_use_reserve_soc": 35.0,
            "discharge_target_soc": 35.0, "charge_target_soc": 75.0,
            "cheap_charge_grid_target_soc": 75.0, "sell_price": 0.40,
            "pv_power": 0.0, "load_power": 500.0,
            "economic_pv_export_opportunity": "OFF", "plan_safe_to_sell_kwh": 0.0,
        }

        result = await coordinator._async_apply_inverter_control(data)

        self.assertEqual(2, result["inverter_tou_active_slot"])
        self.assertEqual("Grid", coordinator.hass.states.get("select.inverter_program_2_charging").state)
        self.assertEqual("75.0", coordinator.hass.states.get("number.inverter_program_2_soc").state)
        self.assertEqual("Grid", coordinator.hass.states.get("select.inverter_program_3_charging").state)
        self.assertEqual("43", coordinator.hass.states.get("number.inverter_program_3_soc").state)

    async def test_profit_recharge_uses_its_own_target_in_selected_tou_period(self):
        now = datetime(2026, 11, 26, 3, 30, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        self.configure_six_deye_tou_slots(coordinator)
        coordinator.hass.states.set("select.inverter_program_2_charging", "No Grid", {"options": ["Grid", "No Grid"]})
        coordinator.hass.states.set("number.inverter_program_2_soc", "16")
        data = {
            "mode": "PROFIT_RECHARGE", "soc": 20.0, "min_soc": 16.0,
            "night_self_use_active": True, "self_use_reserve_soc": 35.0,
            "discharge_target_soc": 35.0, "charge_target_soc": 95.0,
            "profit_recharge_grid_target_soc": 72.0, "sell_price": 0.40,
            "pv_power": 0.0, "load_power": 500.0,
            "economic_pv_export_opportunity": "OFF", "plan_safe_to_sell_kwh": 0.0,
        }

        result = await coordinator._async_apply_inverter_control(data)

        self.assertEqual("PROFIT_RECHARGE", result["inverter_control_executor_mode"])
        self.assertEqual("Grid", coordinator.hass.states.get("select.inverter_program_2_charging").state)
        self.assertEqual("72.0", coordinator.hass.states.get("number.inverter_program_2_soc").state)

    async def test_pv_charge_keeps_tou_at_minimum_soc_for_home_discharge(self):
        now = datetime(2026, 11, 25, 11, 30, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        self.configure_six_deye_tou_slots(coordinator)
        coordinator.hass.states.set("number.inverter_program_4_soc", "95")
        data = {
            "mode": "PV_CHARGE", "soc": 50.0, "min_soc": 16.0,
            "night_self_use_active": False, "self_use_reserve_soc": 35.0,
            "discharge_target_soc": 35.0, "charge_target_soc": 95.0,
            "sell_price": 0.40, "pv_power": 1009.0, "load_power": 1327.0,
            "economic_pv_export_opportunity": "OFF", "plan_safe_to_sell_kwh": 0.0,
        }

        result = await coordinator._async_apply_inverter_control(data)

        self.assertEqual("No Grid", coordinator.hass.states.get("select.inverter_program_4_charging").state)
        self.assertEqual("16.0", coordinator.hass.states.get("number.inverter_program_4_soc").state)
        self.assertEqual("16.0", str(result["inverter_tou_target_soc"]))

    async def test_low_voltage_protection_charges_and_blocks_discharge_even_with_high_soc(self):
        now = datetime(2026, 11, 26, 3, 30, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        self.configure_six_deye_tou_slots(coordinator)
        data = {
            "mode": "BATTERY_VOLTAGE_LOW", "soc": 70.0, "min_soc": 16.0,
            "battery_voltage_low_lock": "ON", "battery_voltage_high_lock": "OFF",
            "battery_voltage_recovery_target_soc": 80.0,
            "night_self_use_active": True, "self_use_reserve_soc": 35.0,
            "discharge_target_soc": 35.0, "charge_target_soc": 75.0,
            "sell_price": 1.20, "pv_power": 0.0, "load_power": 500.0,
            "economic_pv_export_opportunity": "OFF", "plan_safe_to_sell_kwh": 0.0,
        }

        result = await coordinator._async_apply_inverter_control(data)

        self.assertEqual("BATTERY_VOLTAGE_LOW", result["inverter_control_executor_mode"])
        self.assertEqual("on", coordinator.hass.states.get("switch.inverter_battery_grid_charging").state)
        self.assertEqual("0.0", coordinator.hass.states.get("number.inverter_battery_max_discharging_current").state)
        self.assertEqual("Grid", coordinator.hass.states.get("select.inverter_program_2_charging").state)
        self.assertEqual("80.0", coordinator.hass.states.get("number.inverter_program_2_soc").state)

    async def test_high_voltage_protection_stops_monthly_charging(self):
        now = datetime(2026, 11, 26, 3, 30, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        self.configure_six_deye_tou_slots(coordinator)
        data = {
            "mode": "MONTHLY_FULL_CHARGE", "soc": 96.0, "min_soc": 16.0,
            "battery_voltage_low_lock": "OFF", "battery_voltage_high_lock": "ON",
            "night_self_use_active": True, "self_use_reserve_soc": 35.0,
            "discharge_target_soc": 35.0, "charge_target_soc": 100.0,
            "sell_price": 0.40, "pv_power": 0.0, "load_power": 500.0,
            "economic_pv_export_opportunity": "OFF", "plan_safe_to_sell_kwh": 0.0,
        }

        result = await coordinator._async_apply_inverter_control(data)

        self.assertEqual("off", coordinator.hass.states.get("switch.inverter_battery_grid_charging").state)
        self.assertEqual("0.0", coordinator.hass.states.get("number.inverter_battery_max_charging_current").state)
        self.assertEqual("No Grid", coordinator.hass.states.get("select.inverter_program_2_charging").state)
        self.assertIn("ochrona wysokiego napięcia", result["inverter_control_action"])

    async def test_monthly_full_charge_reaches_100_despite_normal_95_percent_lock(self):
        now = datetime(2026, 11, 3, 3, 30, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        self.configure_six_deye_tou_slots(coordinator)
        coordinator.hass.states.set("select.inverter_program_2_charging", "No Grid", {"options": ["Grid", "No Grid"]})
        coordinator.hass.states.set("number.inverter_program_2_soc", "95")
        data = {
            "mode": "MONTHLY_FULL_CHARGE", "soc": 96.0, "min_soc": 16.0,
            "night_self_use_active": True, "self_use_reserve_soc": 35.0,
            "discharge_target_soc": 35.0, "charge_target_soc": 100.0,
            "sell_price": 0.40, "pv_power": 0.0, "load_power": 500.0,
            "economic_pv_export_opportunity": "OFF", "plan_safe_to_sell_kwh": 0.0,
        }

        result = await coordinator._async_apply_inverter_control(data)

        self.assertEqual("MONTHLY_FULL_CHARGE", result["inverter_control_executor_mode"])
        self.assertEqual("on", coordinator.hass.states.get("switch.inverter_battery_grid_charging").state)
        self.assertEqual(80.0, float(coordinator.hass.states.get("number.inverter_battery_max_charging_current").state))
        self.assertEqual("Grid", coordinator.hass.states.get("select.inverter_program_2_charging").state)
        self.assertEqual("100.0", coordinator.hass.states.get("number.inverter_program_2_soc").state)

    async def test_monthly_full_charge_keeps_pv_in_battery_above_95_percent(self):
        now = datetime(2026, 11, 3, 12, 30, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        self.configure_six_deye_tou_slots(coordinator)
        data = {
            "mode": "MONTHLY_FULL_CHARGE_PV", "soc": 96.0, "min_soc": 16.0,
            "night_self_use_active": False, "self_use_reserve_soc": 35.0,
            "discharge_target_soc": 35.0, "charge_target_soc": 100.0,
            "sell_price": 0.80, "pv_power": 5000.0, "load_power": 500.0,
            "economic_pv_export_opportunity": "ON", "plan_safe_to_sell_kwh": 0.0,
        }

        result = await coordinator._async_apply_inverter_control(data)

        self.assertEqual("MONTHLY_FULL_CHARGE_PV", result["inverter_control_executor_mode"])
        self.assertEqual("off", coordinator.hass.states.get("switch.inverter_battery_grid_charging").state)
        self.assertEqual("off", coordinator.hass.states.get("switch.inverter_export_surplus").state)
        self.assertEqual("100.0", coordinator.hass.states.get("number.inverter_program_5_soc").state)

    async def test_wait_mode_restores_self_use_full_current_and_minimum_tou_soc(self):
        now = datetime(2026, 1, 10, 20, 30, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        self.configure_deye(coordinator)
        data = {
            "mode": "WAIT_BETTER_SELL_PRICE", "soc": 35.0, "min_soc": 16.0,
            "night_self_use_active": True, "self_use_reserve_soc": 40.0,
            "discharge_target_soc": 40.0, "sell_price": 0.80,
            "pv_power": 0.0, "load_power": 500.0,
            "economic_pv_export_opportunity": "OFF", "plan_safe_to_sell_kwh": 0.0,
        }

        result = await coordinator._async_apply_inverter_control(data)

        self.assertEqual("Zero Export To CT", coordinator.hass.states.get("select.inverter_work_mode").state)
        self.assertEqual("120.0", coordinator.hass.states.get("number.inverter_battery_max_discharging_current").state)
        self.assertEqual("No Grid", coordinator.hass.states.get("select.inverter_program_1_charging").state)
        self.assertEqual("16.0", coordinator.hass.states.get("number.inverter_program_1_soc").state)
        self.assertNotEqual("5.0", coordinator.hass.states.get("number.inverter_battery_max_discharging_current").state)
        self.assertIn(result["deye_command_confirmation"], {"SENT", "PARTIAL"})

    async def test_weak_pv_protection_blocks_trade_but_not_house_self_use(self):
        now = datetime(2026, 10, 14, 9, 16, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        self.configure_deye(coordinator)
        data = {
            "mode": "WEATHER_HOLD_RESERVE", "soc": 60.0, "min_soc": 16.0,
            "night_self_use_active": False, "self_use_reserve_soc": 60.0,
            "discharge_target_soc": 75.0, "sell_price": 0.80,
            "pv_power": 586.0, "load_power": 1382.0,
            "economic_pv_export_opportunity": "OFF", "plan_safe_to_sell_kwh": 0.0,
        }

        result = await coordinator._async_apply_inverter_control(data)

        self.assertEqual("WEATHER_HOLD_RESERVE", result["inverter_control_executor_mode"])
        self.assertEqual("Zero Export To CT", coordinator.hass.states.get("select.inverter_work_mode").state)
        self.assertEqual("120.0", coordinator.hass.states.get("number.inverter_battery_max_discharging_current").state)
        self.assertEqual("No Grid", coordinator.hass.states.get("select.inverter_program_1_charging").state)
        self.assertEqual("16.0", coordinator.hass.states.get("number.inverter_program_1_soc").state)

    async def test_normal_mode_prioritizes_commands_that_enable_self_use(self):
        """A command limit must not defer TOU SOC while the home imports power."""
        now = datetime(2026, 10, 15, 7, 0, tzinfo=WARSAW)
        coordinator = self.make_coordinator(
            now,
            runtime={"deye_max_changes_per_run": 4},
        )
        self.configure_deye(coordinator)
        coordinator.hass.states.set("switch.inverter_battery_grid_charging", "on")
        coordinator.hass.states.set("switch.inverter_export_surplus", "off")
        coordinator.hass.states.set("number.inverter_battery_max_charging_current", "20")
        data = {
            "mode": "NORMAL", "soc": 48.0, "min_soc": 16.0,
            "night_self_use_active": True, "self_use_reserve_soc": 48.0,
            "discharge_target_soc": 75.0, "sell_price": 1.35,
            "pv_power": 0.0, "load_power": 1167.0,
            "economic_pv_export_opportunity": "OFF", "plan_safe_to_sell_kwh": 0.0,
        }

        result = await coordinator._async_apply_inverter_control(data)

        self.assertEqual("PARTIAL_CHANGE_LIMIT", result["deye_driver_safety_status"])
        self.assertEqual("Zero Export To CT", coordinator.hass.states.get("select.inverter_work_mode").state)
        self.assertEqual("120.0", coordinator.hass.states.get("number.inverter_battery_max_discharging_current").state)
        self.assertEqual("No Grid", coordinator.hass.states.get("select.inverter_program_1_charging").state)
        self.assertEqual("16.0", coordinator.hass.states.get("number.inverter_program_1_soc").state)

    async def test_command_limit_prioritizes_grid_charge_tou_controls(self):
        """The same priority mechanism must still start a planned grid charge."""
        now = datetime(2026, 10, 15, 5, 0, tzinfo=WARSAW)
        coordinator = self.make_coordinator(
            now,
            runtime={"deye_max_changes_per_run": 4},
        )
        self.configure_deye(coordinator)
        coordinator.hass.states.set("switch.inverter_battery_grid_charging", "off")
        coordinator.hass.states.set("number.inverter_program_1_soc", "16")
        data = {
            "mode": "CHEAP_CHARGE", "soc": 25.0, "min_soc": 16.0,
            "night_self_use_active": True, "self_use_reserve_soc": 35.0,
            "discharge_target_soc": 35.0, "charge_target_soc": 75.0,
            "cheap_charge_grid_target_soc": 75.0, "sell_price": 0.40,
            "pv_power": 0.0, "load_power": 500.0,
            "economic_pv_export_opportunity": "OFF", "plan_safe_to_sell_kwh": 0.0,
        }

        result = await coordinator._async_apply_inverter_control(data)

        self.assertEqual("PARTIAL_CHANGE_LIMIT", result["deye_driver_safety_status"])
        self.assertEqual("Zero Export To CT", coordinator.hass.states.get("select.inverter_work_mode").state)
        self.assertEqual("on", coordinator.hass.states.get("switch.inverter_battery_grid_charging").state)
        self.assertEqual("Grid", coordinator.hass.states.get("select.inverter_program_1_charging").state)
        self.assertEqual("75.0", coordinator.hass.states.get("number.inverter_program_1_soc").state)

    async def test_load_installation_restores_zero_export_to_load(self):
        now = datetime(2026, 10, 15, 7, 0, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        self.configure_deye(coordinator)
        coordinator.hass.states.set(
            "select.inverter_work_mode",
            "Export First",
            {"options": ["Export First", "Zero Export To CT", "Zero Export To Load"]},
        )
        data = {
            "mode": "NORMAL", "soc": 48.0, "min_soc": 16.0,
            "installation_type": "LOAD", "night_self_use_active": True,
            "self_use_reserve_soc": 48.0, "discharge_target_soc": 75.0,
            "sell_price": 1.35, "pv_power": 0.0, "load_power": 1167.0,
            "economic_pv_export_opportunity": "OFF", "plan_safe_to_sell_kwh": 0.0,
        }

        await coordinator._async_apply_inverter_control(data)

        self.assertEqual("Zero Export To Load", coordinator.hass.states.get("select.inverter_work_mode").state)
        self.assertEqual("120.0", coordinator.hass.states.get("number.inverter_battery_max_discharging_current").state)
        self.assertEqual("No Grid", coordinator.hass.states.get("select.inverter_program_1_charging").state)
        self.assertEqual("16.0", coordinator.hass.states.get("number.inverter_program_1_soc").state)

    def test_grid_presence_sensor_detects_off_grid_from_zero_voltage(self):
        coordinator = self.make_coordinator(datetime(2026, 10, 27, 12, 0, tzinfo=WARSAW))
        coordinator.entry.options[CONF_GRID_CONNECTION_SENSOR] = "sensor.inverter_grid_voltage_l1"
        coordinator.hass.states.set(
            "sensor.inverter_grid_voltage_l1",
            "0",
            {"unit_of_measurement": "V"},
        )

        connected, status, source = coordinator._grid_connection_state()

        self.assertFalse(connected)
        self.assertEqual("OFF-GRID", status)
        self.assertIn("=0", source)

    def test_zero_grid_power_alone_does_not_guess_an_outage(self):
        coordinator = self.make_coordinator(datetime(2026, 10, 27, 12, 0, tzinfo=WARSAW))
        coordinator.hass.states.set("sensor.inverter_grid_power", "0")

        connected, status, _source = coordinator._grid_connection_state()

        self.assertIsNone(connected)
        self.assertEqual("NIEZNANY", status)

    def test_standard_deye_grid_voltage_is_discovered_from_grid_power_entity(self):
        coordinator = self.make_coordinator(datetime(2026, 10, 27, 12, 0, tzinfo=WARSAW))
        coordinator.entry.data["grid_power_sensor"] = "sensor.inverter_grid_power"
        coordinator.hass.states.set(
            "sensor.inverter_grid_voltage_l1",
            "230.4",
            {"unit_of_measurement": "V"},
        )

        connected, status, source = coordinator._grid_connection_state()

        self.assertTrue(connected)
        self.assertEqual("ON-GRID", status)
        self.assertIn("auto:", source)

    async def test_off_grid_uses_pv_for_home_and_battery_without_grid_trade(self):
        now = datetime(2026, 10, 27, 12, 0, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        self.configure_deye(coordinator)
        data = {
            "mode": "OFF_GRID", "soc": 55.0, "min_soc": 16.0,
            "installation_type": "CT", "night_self_use_active": False,
            "self_use_reserve_soc": 35.0, "discharge_target_soc": 35.0,
            "sell_price": 1.20, "pv_power": 8000.0, "load_power": 1800.0,
            "economic_pv_export_opportunity": "ON", "plan_safe_to_sell_kwh": 12.0,
        }

        result = await coordinator._async_apply_inverter_control(data)

        self.assertEqual("OFF_GRID", result["inverter_control_executor_mode"])
        self.assertEqual("Zero Export To CT", coordinator.hass.states.get("select.inverter_work_mode").state)
        self.assertEqual("off", coordinator.hass.states.get("switch.inverter_battery_grid_charging").state)
        self.assertEqual("off", coordinator.hass.states.get("switch.inverter_export_surplus").state)
        self.assertEqual(80.0, float(coordinator.hass.states.get("number.inverter_battery_max_charging_current").state))
        self.assertEqual("120.0", coordinator.hass.states.get("number.inverter_battery_max_discharging_current").state)
        self.assertEqual("No Grid", coordinator.hass.states.get("select.inverter_program_1_charging").state)
        self.assertEqual("16.0", coordinator.hass.states.get("number.inverter_program_1_soc").state)
        self.assertIn("nadwyżka ładuje magazyn", result["inverter_control_action"])

    async def test_off_grid_load_installation_keeps_zero_export_to_load(self):
        now = datetime(2026, 10, 27, 12, 0, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        self.configure_deye(coordinator)
        coordinator.hass.states.set(
            "select.inverter_work_mode",
            "Export First",
            {"options": ["Export First", "Zero Export To CT", "Zero Export To Load"]},
        )
        data = {
            "mode": "OFF_GRID", "soc": 55.0, "min_soc": 16.0,
            "installation_type": "LOAD", "night_self_use_active": False,
            "self_use_reserve_soc": 35.0, "discharge_target_soc": 35.0,
            "sell_price": 1.20, "pv_power": 8000.0, "load_power": 1800.0,
            "economic_pv_export_opportunity": "ON", "plan_safe_to_sell_kwh": 12.0,
        }

        await coordinator._async_apply_inverter_control(data)

        self.assertEqual("Zero Export To Load", coordinator.hass.states.get("select.inverter_work_mode").state)

    async def test_off_grid_command_limit_prioritizes_island_operation(self):
        now = datetime(2026, 10, 27, 12, 0, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now, runtime={"deye_max_changes_per_run": 6})
        self.configure_deye(coordinator)
        coordinator.hass.states.set("switch.inverter_battery_grid_charging", "on")
        coordinator.hass.states.set("number.inverter_battery_max_charging_current", "0")
        data = {
            "mode": "OFF_GRID", "soc": 55.0, "min_soc": 16.0,
            "installation_type": "CT", "night_self_use_active": False,
            "self_use_reserve_soc": 35.0, "discharge_target_soc": 35.0,
            "sell_price": 1.20, "pv_power": 8000.0, "load_power": 1800.0,
            "economic_pv_export_opportunity": "ON", "plan_safe_to_sell_kwh": 12.0,
        }

        result = await coordinator._async_apply_inverter_control(data)

        self.assertEqual("PARTIAL_CHANGE_LIMIT", result["deye_driver_safety_status"])
        self.assertEqual("Zero Export To CT", coordinator.hass.states.get("select.inverter_work_mode").state)
        self.assertEqual("off", coordinator.hass.states.get("switch.inverter_battery_grid_charging").state)
        self.assertEqual("off", coordinator.hass.states.get("switch.inverter_export_surplus").state)
        self.assertEqual(80.0, float(coordinator.hass.states.get("number.inverter_battery_max_charging_current").state))
        self.assertEqual(120.0, float(coordinator.hass.states.get("number.inverter_battery_max_discharging_current").state))
        self.assertEqual("No Grid", coordinator.hass.states.get("select.inverter_program_1_charging").state)
        self.assertEqual("43", coordinator.hass.states.get("number.inverter_program_1_soc").state)

    async def test_full_battery_stops_charge_and_exports_positive_price_pv(self):
        now = datetime(2026, 6, 10, 12, 0, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        self.configure_deye(coordinator)
        coordinator.hass.states.set("select.inverter_work_mode", "Zero Export To CT")
        data = {
            "mode": "PV_CHARGE", "soc": 100.0, "min_soc": 16.0,
            "night_self_use_active": False, "self_use_reserve_soc": 35.0,
            "discharge_target_soc": 35.0, "sell_price": 0.78,
            "pv_power": 8000.0, "load_power": 800.0,
            "economic_pv_export_opportunity": "ON", "plan_safe_to_sell_kwh": 0.0,
        }

        await coordinator._async_apply_inverter_control(data)

        self.assertEqual("Export First", coordinator.hass.states.get("select.inverter_work_mode").state)
        self.assertEqual("0.0", coordinator.hass.states.get("number.inverter_battery_max_charging_current").state)
        self.assertEqual("off", coordinator.hass.states.get("switch.inverter_battery_grid_charging").state)
        self.assertEqual("on", coordinator.hass.states.get("switch.inverter_export_surplus").state)

    async def test_pv_price_export_stops_battery_charge_and_enables_solar_sale(self):
        """A deferred PV charge must really send the current surplus to grid."""
        now = datetime(2026, 10, 17, 6, 36, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        self.configure_deye(coordinator)
        coordinator.hass.states.set("switch.inverter_battery_grid_charging", "on")
        coordinator.hass.states.set("switch.inverter_export_surplus", "off")
        data = {
            "mode": "PV_PRICE_EXPORT", "soc": 52.0, "min_soc": 16.0,
            "night_self_use_active": False, "self_use_reserve_soc": 35.0,
            "discharge_target_soc": 35.0, "charge_target_soc": 58.0,
            "sell_price": 0.95, "pv_power": 4016.0, "load_power": 1431.0,
            "economic_pv_export_opportunity": "ON", "plan_safe_to_sell_kwh": 0.0,
        }

        result = await coordinator._async_apply_inverter_control(data)

        self.assertEqual("PV_PRICE_EXPORT", result["inverter_control_executor_mode"])
        self.assertEqual("Zero Export To CT", coordinator.hass.states.get("select.inverter_work_mode").state)
        self.assertEqual("off", coordinator.hass.states.get("switch.inverter_battery_grid_charging").state)
        self.assertEqual("on", coordinator.hass.states.get("switch.inverter_export_surplus").state)
        self.assertEqual("0.0", coordinator.hass.states.get("number.inverter_battery_max_charging_current").state)
        self.assertEqual("120.0", coordinator.hass.states.get("number.inverter_battery_max_discharging_current").state)

    async def test_low_price_pv_window_restores_charge_current_after_export(self):
        """The later selected low-price hour must resume battery charging."""
        now = datetime(2026, 10, 17, 12, 0, tzinfo=WARSAW)
        coordinator = self.make_coordinator(now)
        self.configure_deye(coordinator)
        coordinator.hass.states.set("select.inverter_work_mode", "Zero Export To CT")
        coordinator.hass.states.set("number.inverter_battery_max_charging_current", "0")
        data = {
            "mode": "PV_LOW_PRICE_CHARGE", "soc": 52.0, "min_soc": 16.0,
            "night_self_use_active": False, "self_use_reserve_soc": 35.0,
            "discharge_target_soc": 35.0, "charge_target_soc": 58.0,
            "sell_price": 0.62, "pv_power": 4016.0, "load_power": 1431.0,
            "economic_pv_export_opportunity": "OFF", "plan_safe_to_sell_kwh": 0.0,
        }

        await coordinator._async_apply_inverter_control(data)

        self.assertEqual("80.0", coordinator.hass.states.get("number.inverter_battery_max_charging_current").state)
        self.assertEqual("off", coordinator.hass.states.get("switch.inverter_battery_grid_charging").state)


if __name__ == "__main__":
    unittest.main()
