from __future__ import annotations

from datetime import date, datetime, timedelta
import logging
import math
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util
from .grid_shift import GridShiftHour, plan_grid_shift
from .huawei_ac import AC_TO_BATTERY, huawei_charge_budget_w, huawei_charge_current_a
from .pro_grid import PRO_GRID_DEYE_SUM, PRO_GRID_OFF, build_pro_grid_balance
from .pro_group import (
    GROUP_EXPORT_RECOVERY_S,
    GROUP_PRICE_MAX_AGE_S,
    GROUP_READBACK_MAX_AGE_S,
    ExportDecision,
    ExportMember,
    plan_group_export,
)
from .learning import monthly_full_charge_state, update_learning
from .planner import build_planner_data

from .const import (
    DOMAIN,
    CONF_SOC_SENSOR,
    CONF_BATTERY_POWER_SENSOR,
    CONF_BATTERY_VOLTAGE_SENSOR,
    CONF_PV_POWER_SENSOR,
    CONF_PV_INSTALLED_KWP,
    CONF_LOAD_POWER_SENSOR,
    CONF_GRID_POWER_SENSOR,
    CONF_GRID_CONNECTION_SENSOR,
    CONF_PRO_GRID_SOURCE,
    CONF_PRO_DEYE_IMPORT_POSITIVE,
    CONF_PRO_DEYE_EXPORT_POSITIVE,
    CONF_PRO_EXTERNAL_GRID_SENSOR,
    CONF_PRO_EXTERNAL_IMPORT_POSITIVE,
    CONF_PRO_GRID_COVERAGE_CONFIRMED,
    CONF_PRO_GROUP_ENABLED,
    CONF_PRO_GROUP_LIMIT_W,
    CONF_PRO_GROUP_LIMITS_CONFIRMED,
    CONF_PRO_GROUP_FIRST_EXPORT_CAP,
    CONF_PRO_GROUP_SECOND_EXPORT_CAP,
    CONF_PRO_GROUP_SECOND_SOLAR_SELL,
    CONF_PRO_GROUP_SECOND_WORK_MODE,
    CONF_PRO_GROUP_SECOND_GRID,
    CONF_HUAWEI_AC_ENABLED,
    CONF_HUAWEI_AC_POWER_SENSOR,
    CONF_HUAWEI_AC_GARAGE_RESERVE_W,
    CONF_HUAWEI_AC_MAX_CURRENT_A,
    CONF_HUAWEI_AC_GRID_METER_CONFIRMED,
    DEFAULT_HUAWEI_AC_POWER_SENSOR,
    DEFAULT_HUAWEI_AC_GARAGE_RESERVE_W,
    HUAWEI_AC_CHARGE,
    CONF_BUY_PRICE_SENSOR,
    CONF_SELL_PRICE_SENSOR,
    CONF_PV_FORECAST_TODAY_SENSOR,
    CONF_PV_FORECAST_TOMORROW_SENSOR,
    CONF_INSTALLATION_TYPE,
    CONF_BATTERY_CAPACITY_KWH,
    CONF_MIN_SOC,
    CONF_EMERGENCY_SOC,
    CONF_NIGHT_CONSUMPTION_KWH,
    CONF_NIGHT_SAFETY_MARGIN,
    CONF_MIN_NIGHT_RESERVE_SOC,
    CONF_BATTERY_DISCHARGE_POSITIVE,
    CONF_GRID_IMPORT_POSITIVE,
    CONF_INVERTER_GRID_CHARGING_SWITCH,
    CONF_INVERTER_EXPORT_SURPLUS_SWITCH,
    CONF_INVERTER_MAX_CHARGE_CURRENT_NUMBER,
    CONF_INVERTER_MAX_DISCHARGE_CURRENT_NUMBER,
    CONF_INVERTER_WORK_MODE_SELECT,
    CONF_INVERTER_WORK_MODE_SELL_OPTION,
    CONF_INVERTER_WORK_MODE_PV_CHARGE_OPTION,
    DEFAULT_PSTRYK_BUY_PRICE_SENSOR,
    DEFAULT_PSTRYK_BUY_PRICE_TOMORROW_SENSOR,
    DEFAULT_PSTRYK_SELL_PRICE_SENSOR,
    DEFAULT_PSTRYK_SELL_PRICE_TOMORROW_SENSOR,
    MODERN_PSTRYK_BUY_PRICE_SENSOR,
    MODERN_PSTRYK_SELL_PRICE_SENSOR,
    MODERN_PSTRYK_BUY_PRICE_SCHEDULE_SENSOR,
    MODERN_PSTRYK_SELL_PRICE_SCHEDULE_SENSOR,
    DEFAULT_BATTERY_CAPACITY_KWH,
    DEFAULT_MIN_SOC,
    DEFAULT_EMERGENCY_SOC,
    DEFAULT_NIGHT_CONSUMPTION_KWH,
    DEFAULT_NIGHT_SAFETY_MARGIN,
    DEFAULT_MIN_NIGHT_RESERVE_SOC,
    DEFAULT_INVERTER_WORK_MODE_SELECT,
    DEFAULT_INVERTER_WORK_MODE_SELL_OPTION,
    DEFAULT_INVERTER_WORK_MODE_PV_CHARGE_OPTION,
    DEFAULT_INVERTER_WORK_MODE_LOAD_OPTION,
    DEFAULT_INSTALLATION_TYPE,
    INSTALLATION_TYPE_LOAD,
)

_LOGGER = logging.getLogger(__name__)

INVERTER_GRID_CHARGING = "switch.inverter_battery_grid_charging"
INVERTER_EXPORT_SURPLUS = "switch.inverter_export_surplus"
INVERTER_MAX_CHARGE_CURRENT = "number.inverter_battery_max_charging_current"
INVERTER_MAX_DISCHARGE_CURRENT = "number.inverter_battery_max_discharging_current"
HOMEON_EXPORT_TARGET_W = 10000
HOMEON_CHARGE_CURRENT_A = 80
HOMEON_DISCHARGE_CURRENT_A = 120
HOMEON_SAFE_DISCHARGE_CURRENT_A = 20


class HomeOnEnergyCoordinator(DataUpdateCoordinator):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry

        super().__init__(
            hass,
            _LOGGER,
            name="HomeOn Energy Manager",
            update_interval=timedelta(seconds=30),
            config_entry=entry,
        )

    def _runtime_float(self, key: str, default: float) -> float:
        store = self.hass.data.get(DOMAIN, {}).get(self.entry.entry_id, {})
        value = store.get(key, self.entry.options.get(key, default))
        try:
            return float(value)
        except Exception:
            return float(default)

    def _conf_float(self, key: str, default: float) -> float:
        try:
            runtime = self.hass.data.get(DOMAIN, {}).get(self.entry.entry_id, {})
            value = runtime.get(
                key,
                self.entry.options.get(key, self.entry.data.get(key, default)),
            )
            return float(value)
        except Exception:
            return default

    def _conf_bool(self, key: str, default: bool) -> bool:
        value = self.entry.options.get(key, self.entry.data.get(key, default))
        return bool(value)

    def _conf_value(self, key: str, default: Any = None) -> Any:
        return self.entry.options.get(key, self.entry.data.get(key, default))

    def _huawei_ac_sessions(self) -> dict[str, bool]:
        # Keep ownership across a configuration reload in the same HA session.
        return self.hass.data.setdefault(f"{DOMAIN}_huawei_ac_sessions", {})

    def _fresh_state(self, entity_id: str, max_age_s: float):
        state = self.hass.states.get(entity_id)
        if state is None or str(state.state).strip().lower() in {"", "unknown", "unavailable", "none"}:
            return None
        reported = getattr(state, "last_reported", None) or getattr(state, "last_updated", None)
        if reported is None or not 0 <= dt_util.now().timestamp() - reported.timestamp() <= max_age_s:
            return None
        return state

    def _fresh_power_w(self, entity_id: str, max_age_s: float) -> float | None:
        state = self._fresh_state(entity_id, max_age_s)
        if state is None:
            return None
        unit = str(state.attributes.get("unit_of_measurement", "")).strip().lower()
        multiplier = {"w": 1.0, "kw": 1000.0, "mw": 1_000_000.0}.get(unit)
        value = self._as_float(state.state, None)
        return value * multiplier if multiplier is not None and value is not None and math.isfinite(value) else None

    def _huawei_ac_plan(
        self, *, grid_connected: bool | None, battery_voltage: dict[str, Any],
        soc: float, min_soc: float, charge_target_soc: float, normal_mode: str,
    ) -> dict[str, Any]:
        enabled = self._conf_bool(CONF_HUAWEI_AC_ENABLED, False)
        result = {
            "huawei_ac_enabled": enabled,
            "huawei_ac_status": "WYŁĄCZONE",
            "huawei_ac_reason": "Ładowanie AC Huawei jest wyłączone w ustawieniach",
            "huawei_ac_meter_status": "NIEPOTWIERDZONY — TRYB SZACUNKOWY",
            "huawei_ac_power_w": None,
            "huawei_ac_surplus_w": None,
            "huawei_ac_target_current_a": 0.0,
            "huawei_ac_import_w": None,
            "huawei_ac_export_w": None,
        }
        if not enabled:
            return result

        huawei_entity = str(self._conf_value(CONF_HUAWEI_AC_POWER_SENSOR) or DEFAULT_HUAWEI_AC_POWER_SENSOR)
        grid_entity = str(self._conf_value(CONF_GRID_POWER_SENSOR) or "")
        verified_meter = self._conf_bool(CONF_HUAWEI_AC_GRID_METER_CONFIRMED, False)
        measured_grid_w = self._fresh_power_w(grid_entity, 120) if verified_meter and grid_entity != huawei_entity else None
        if measured_grid_w is not None and not self._conf_bool(CONF_GRID_IMPORT_POSITIVE, True):
            measured_grid_w = -measured_grid_w
        if verified_meter:
            result["huawei_ac_meter_status"] = (
                "POMIAR PRZYŁĄCZA" if measured_grid_w is not None else "POTWIERDZONY POMIAR NIEDOSTĘPNY"
            )
        if measured_grid_w is not None and grid_connected is True:
            result["huawei_ac_import_w"] = round(max(0.0, measured_grid_w), 1)
            result["huawei_ac_export_w"] = round(max(0.0, -measured_grid_w), 1)

        sun = self.hass.states.get("sun.sun")
        daylight = str(sun.state) if sun is not None else ""
        huawei_w = 0.0 if daylight == "below_horizon" else self._fresh_power_w(huawei_entity, 300)
        reserve_w = self._conf_float(CONF_HUAWEI_AC_GARAGE_RESERVE_W, DEFAULT_HUAWEI_AC_GARAGE_RESERVE_W)
        reserve_w = max(0.0, reserve_w) if math.isfinite(reserve_w) else DEFAULT_HUAWEI_AC_GARAGE_RESERVE_W
        if huawei_w is not None:
            huawei_w = max(0.0, huawei_w)
            result["huawei_ac_power_w"] = round(huawei_w, 1)
            result["huawei_ac_surplus_w"] = round(max(0.0, huawei_w - reserve_w), 1)

        result["huawei_ac_status"] = "WSTRZYMANE"
        # Preserve the priority of existing schedules and protections. If the
        # same raw Huawei entity was selected as PV, it is not native Deye PV.
        pv_entity = str(self._conf_value(CONF_PV_POWER_SENSOR) or "")
        compatible_mode = normal_mode in {"NORMAL", "EXPENSIVE_SELF_USE", "PV_REALITY_HOLD"} or (
            normal_mode == "PV_CHARGE" and pv_entity == huawei_entity
        )
        limit_a = min(self._conf_float(CONF_HUAWEI_AC_MAX_CURRENT_A, 0.0),
                      self._runtime_float("inverter_charge_current_a", HOMEON_CHARGE_CURRENT_A))
        target_soc = min(95, math.floor(charge_target_soc)) if math.isfinite(charge_target_soc) else 0
        full_lock = bool(getattr(self, "_homeon_full_soc_charge_lock", False)) and soc > 90.0
        voltage_v = self._as_float(battery_voltage.get("voltage"), 0.0) or 0.0
        voltage_entity = str(battery_voltage.get("entity") or "")
        if daylight == "below_horizon":
            result["huawei_ac_reason"] = "Noc — produkcja Huawei 0 W"
        elif daylight != "above_horizon":
            result["huawei_ac_reason"] = "Brak stanu sun.sun — nie potwierdzono dnia"
        elif huawei_w is None:
            result["huawei_ac_reason"] = "Brak świeżego odczytu mocy Huawei w dzień"
        elif grid_connected is not True:
            result["huawei_ac_reason"] = "Brak potwierdzenia połączenia Deye z siecią"
        elif verified_meter and measured_grid_w is None:
            result["huawei_ac_reason"] = "Potwierdzony pomiar sieci jest niedostępny lub nieaktualny"
        elif not math.isfinite(soc) or min_soc + 1.0 >= soc:
            result["huawei_ac_reason"] = "Pierwszeństwo ma ochrona minimalnego SOC"
        elif soc + 1.0 >= target_soc or full_lock:
            result["huawei_ac_reason"] = "Cel SOC osiągnięty lub magazyn pełny"
        elif not compatible_mode:
            result["huawei_ac_reason"] = f"Pierwszeństwo ma tryb {normal_mode}"
        elif not battery_voltage.get("available") or battery_voltage.get("high_lock") or battery_voltage.get("low_lock") or not math.isfinite(voltage_v) or voltage_v <= 0.0 or self._fresh_state(voltage_entity, 300) is None:
            result["huawei_ac_reason"] = "Brak świeżego, bezpiecznego odczytu napięcia baterii"
        elif not math.isfinite(limit_a) or limit_a <= 0.0:
            result["huawei_ac_reason"] = "Ustaw dodatni, bezpieczny limit prądu AC Huawei"
        else:
            grid_switch = str(self._conf_value(CONF_INVERTER_GRID_CHARGING_SWITCH) or INVERTER_GRID_CHARGING)
            state = self.hass.states.get(grid_switch)
            if state is None:
                state = self.hass.states.get("switch.ss_grid_charge_enabled")
            active_ac_w = 0.0
            if measured_grid_w is not None and state is not None and state.state == "on" and self._huawei_ac_sessions().get(self.entry.entry_id):
                battery_w = self._fresh_power_w(str(self._conf_value(CONF_BATTERY_POWER_SENSOR) or ""), 120)
                native_pv_w = 0.0 if pv_entity == huawei_entity else self._fresh_power_w(pv_entity, 120)
                if battery_w is not None and native_pv_w is not None:
                    charge_w = -battery_w if self._conf_bool(CONF_BATTERY_DISCHARGE_POSITIVE, True) else battery_w
                    active_ac_w = max(0.0, charge_w - max(0.0, native_pv_w)) / AC_TO_BATTERY
            budget_w = huawei_charge_budget_w(
                max(0.0, huawei_w - reserve_w), grid_import_signed_w=measured_grid_w,
                active_charge_ac_w=active_ac_w,
            )
            result["huawei_ac_reason"] = "Za mała nadwyżka Huawei lub brak zapasu na przyłączu"
            if budget_w > 0.0:
                result.update({
                    "huawei_ac_status": "PLAN",
                    "huawei_ac_reason": (
                        "Ładowanie z nadwyżki Huawei z korektą z pomiaru przyłącza"
                        if measured_grid_w is not None else
                        "Ładowanie szacunkowe z Huawei — możliwy import z sieci"
                    ),
                    "huawei_ac_budget_w": budget_w,
                    "huawei_ac_voltage_v": voltage_v,
                    "huawei_ac_current_cap_a": limit_a,
                    "huawei_ac_target_soc": target_soc,
                })
        return result

    def _grid_connection_state(self) -> tuple[bool | None, str, str]:
        """Read an optional grid-presence entity without guessing from grid power.

        A zero grid-power value is valid both during exact zero export and during
        an outage, so it must never be the sole off-grid signal.  The configured
        entity may be a connectivity binary sensor, a text status sensor or a
        phase-voltage sensor.
        """
        entity_id = str(self._conf_value(CONF_GRID_CONNECTION_SENSOR, "") or "").strip()
        automatically_selected = False
        if not entity_id:
            grid_power_entity = str(self._conf_value(CONF_GRID_POWER_SENSOR, "") or "").strip()
            automatic_candidates: list[str] = []
            for source, replacement in (
                ("grid_power", "grid_connected"),
                ("grid_power", "grid_voltage_l1"),
                ("grid_power", "grid_voltage"),
                ("grid_ct_power", "grid_voltage_l1"),
            ):
                if source in grid_power_entity:
                    candidate = grid_power_entity.replace(source, replacement, 1)
                    if candidate not in automatic_candidates:
                        automatic_candidates.append(candidate)
            for candidate in automatic_candidates:
                if self.hass.states.get(candidate) is not None:
                    entity_id = candidate
                    automatically_selected = True
                    break
        if not entity_id:
            return None, "NIEZNANY", "Nie skonfigurowano encji obecności sieci"

        state = self.hass.states.get(entity_id)
        if state is None:
            return None, "NIEZNANY", f"Brak encji {entity_id}"

        raw = str(state.state or "").strip()
        normalized = " ".join(
            raw.lower()
            .replace("_", " ")
            .replace("-", " ")
            .split()
        )
        if normalized in {"", "unknown", "unavailable", "none", "null"}:
            return None, "NIEZNANY", f"{entity_id}: stan {raw or 'pusty'}"

        offline_values = {
            "off", "false", "no", "nie", "0", "offline", "disconnected",
            "not connected", "grid lost", "grid fail", "blackout", "island",
            "islanding", "off grid", "brak sieci", "awaria sieci",
        }
        online_values = {
            "on", "true", "yes", "tak", "1", "online", "connected",
            "grid connected", "on grid", "normal", "sieć obecna", "siec obecna",
        }
        offline_fragments = ("off grid", "grid lost", "grid fail", "brak sieci", "awaria sieci")
        online_fragments = ("on grid", "grid connected", "sieć obecna", "siec obecna")
        if normalized in offline_values or any(fragment in normalized for fragment in offline_fragments):
            prefix = "auto: " if automatically_selected else ""
            return False, "OFF-GRID", f"{prefix}{entity_id}={raw}"
        if normalized in online_values or any(fragment in normalized for fragment in online_fragments):
            prefix = "auto: " if automatically_selected else ""
            return True, "ON-GRID", f"{prefix}{entity_id}={raw}"

        unit = str(state.attributes.get("unit_of_measurement", "") or "").strip().lower()
        voltage_entity = "voltage" in entity_id.lower() or unit in {"v", "volt", "volts"}
        if voltage_entity:
            value = self._as_float(raw, None)
            if value is not None:
                if value <= 50.0:
                    prefix = "auto: " if automatically_selected else ""
                    return False, "OFF-GRID", f"{prefix}{entity_id}={value:g} V"
                if value >= 80.0:
                    prefix = "auto: " if automatically_selected else ""
                    return True, "ON-GRID", f"{prefix}{entity_id}={value:g} V"

        return None, "NIEZNANY", f"Nie rozpoznano stanu {entity_id}={raw}"

    def _battery_voltage_state(self) -> dict[str, Any]:
        """Read battery voltage and apply independent low/high hysteresis."""
        configured_entity = str(
            self._conf_value(CONF_BATTERY_VOLTAGE_SENSOR, "") or ""
        ).strip()
        entity_id = configured_entity
        source = "Konfiguracja"

        if not entity_id:
            source = "Automatyczne wykrywanie"
            candidates: list[str] = ["sensor.inverter_battery_voltage"]
            for base in (
                str(self._conf_value(CONF_BATTERY_POWER_SENSOR, "") or ""),
                str(self._conf_value(CONF_SOC_SENSOR, "") or ""),
            ):
                for old in ("battery_power", "battery_soc", "battery_capacity", "battery"):
                    if old in base:
                        candidate = base.replace(old, "battery_voltage", 1)
                        if candidate not in candidates:
                            candidates.append(candidate)
            entity_id = next(
                (candidate for candidate in candidates if self.hass.states.get(candidate) is not None),
                "",
            )

        nominal_v = max(1.0, self._runtime_float("battery_nominal_voltage_v", 51.2))
        low_stop_v = self._runtime_float("battery_low_voltage_stop_v", 0.0)
        low_recovery_v = self._runtime_float("battery_low_voltage_recovery_v", 0.0)
        high_recovery_v = self._runtime_float("battery_high_voltage_recovery_v", 0.0)
        high_stop_v = self._runtime_float("battery_high_voltage_stop_v", 0.0)
        custom_thresholds = all(
            value > 0.0
            for value in (low_stop_v, low_recovery_v, high_recovery_v, high_stop_v)
        )

        if low_stop_v <= 0.0:
            low_stop_v = nominal_v * 0.84
        if low_recovery_v <= 0.0:
            low_recovery_v = nominal_v * 0.90
        if high_recovery_v <= 0.0:
            high_recovery_v = nominal_v * 1.08
        if high_stop_v <= 0.0:
            high_stop_v = nominal_v * 1.12

        base = {
            "available": False,
            "configured": bool(configured_entity),
            "entity": entity_id or "-",
            "source": source,
            "voltage": 0.0,
            "nominal_voltage": round(nominal_v, 1),
            "low_stop": round(low_stop_v, 1),
            "low_recovery": round(low_recovery_v, 1),
            "high_recovery": round(high_recovery_v, 1),
            "high_stop": round(high_stop_v, 1),
            "low_lock": bool(getattr(self, "_homeon_battery_low_voltage_lock", False)),
            "high_lock": bool(getattr(self, "_homeon_battery_high_voltage_lock", False)),
            "status": "BRAK ENCJI",
            "reason": "Nie skonfigurowano i nie wykryto encji napięcia baterii",
        }
        if not entity_id:
            return base

        state = self.hass.states.get(entity_id)
        if state is None or str(state.state).strip().lower() in {
            "", "unknown", "unavailable", "none", "null",
        }:
            base["status"] = "BRAK ODCZYTU"
            base["reason"] = f"Encja {entity_id} nie udostępnia prawidłowego napięcia"
            return base

        voltage_v = self._as_float(state.state, None)
        if voltage_v is None or voltage_v <= 0.0:
            base["status"] = "BŁĘDNY ODCZYT"
            base["reason"] = f"Nieprawidłowe napięcie {state.state} z {entity_id}"
            return base
        unit = str(state.attributes.get("unit_of_measurement", "") or "").strip().lower()
        if unit == "kv":
            voltage_v *= 1000.0

        threshold_order_valid = (
            0.0 < low_stop_v < low_recovery_v < high_recovery_v < high_stop_v
        )
        nominal_matches = 0.65 * nominal_v <= voltage_v <= 1.35 * nominal_v
        if not threshold_order_valid:
            base.update({
                "status": "BŁĘDNE PROGI",
                "voltage": round(voltage_v, 1),
                "reason": "Progi muszą rosnąć: niski STOP < niski POWRÓT < wysoki POWRÓT < wysoki STOP",
            })
            return base
        if not nominal_matches and not custom_thresholds:
            base.update({
                "status": "WYMAGA KONFIGURACJI",
                "voltage": round(voltage_v, 1),
                "reason": (
                    f"Odczyt {voltage_v:.1f} V nie pasuje do napięcia nominalnego "
                    f"{nominal_v:.1f} V — ustaw właściwe napięcie dla magazynu LV/HV"
                ),
            })
            return base

        low_lock = bool(getattr(self, "_homeon_battery_low_voltage_lock", False))
        high_lock = bool(getattr(self, "_homeon_battery_high_voltage_lock", False))
        if voltage_v <= low_stop_v:
            low_lock = True
            high_lock = False
        elif low_lock and voltage_v >= low_recovery_v:
            low_lock = False
        if voltage_v >= high_stop_v:
            high_lock = True
            low_lock = False
        elif high_lock and voltage_v <= high_recovery_v:
            high_lock = False
        self._homeon_battery_low_voltage_lock = low_lock
        self._homeon_battery_high_voltage_lock = high_lock

        if low_lock:
            status = "NISKIE NAPIĘCIE"
            reason = (
                f"Napięcie {voltage_v:.1f} V — ochrona rozładowania aktywna do "
                f"{low_recovery_v:.1f} V"
            )
        elif high_lock:
            status = "WYSOKIE NAPIĘCIE"
            reason = (
                f"Napięcie {voltage_v:.1f} V — ochrona ładowania aktywna do spadku "
                f"poniżej {high_recovery_v:.1f} V"
            )
        else:
            status = "OK"
            reason = f"Napięcie baterii {voltage_v:.1f} V mieści się w bezpiecznym zakresie"

        base.update({
            "available": True,
            "voltage": round(voltage_v, 1),
            "low_lock": low_lock,
            "high_lock": high_lock,
            "status": status,
            "reason": reason,
        })
        return base

    @staticmethod
    def _reserve_pv_forecast(
        pv_today_kwh: float,
        pv_tomorrow_kwh: float,
        forecast_factor: float,
        local_hour: int,
    ) -> tuple[float, str]:
        """Select the forecast which can refill the battery after the night."""
        use_today = local_hour < 12
        raw_forecast = pv_today_kwh if use_today else pv_tomorrow_kwh
        return (
            max(0.0, raw_forecast * forecast_factor),
            "dzisiaj" if use_today else "jutro",
        )

    def _price_entity_ids(
        self,
        key: str,
        pstryk_current: str,
        pstryk_tomorrow: str,
    ) -> list[str]:
        configured = self._conf_value(key)
        explicit_option = self.entry.options.get(key)

        # The state of a Pstryk "tomorrow" sensor is the daily average.
        # It must never be used as the current hourly price. If it was
        # accidentally selected in an older configuration, normalize it to
        # the matching current-price entity and keep tomorrow only as schedule.
        configured_text = str(configured) if configured else None
        explicit_text = str(explicit_option) if explicit_option else None
        if configured_text == pstryk_tomorrow:
            configured_text = pstryk_current
        if explicit_text == pstryk_tomorrow:
            explicit_text = pstryk_current

        modern_current = (
            MODERN_PSTRYK_BUY_PRICE_SENSOR
            if key == CONF_BUY_PRICE_SENSOR
            else MODERN_PSTRYK_SELL_PRICE_SENSOR
        )

        def usable(entity_id: str | None) -> bool:
            if not entity_id:
                return False
            state = self.hass.states.get(entity_id)
            return bool(
                state is not None
                and state.state not in (None, "", "unknown", "unavailable")
            )

        if usable(explicit_text):
            current = explicit_text
        elif usable(pstryk_current):
            current = pstryk_current
        elif usable(modern_current):
            current = modern_current
        elif configured_text:
            current = configured_text
        elif self.hass.states.get(modern_current) is not None:
            current = modern_current
        else:
            current = pstryk_current

        entities = [current]

        def append_schedule(base_current: str, base_schedule: str) -> None:
            """Append the schedule belonging to the selected Pstryk instance."""
            if current != base_current and not current.startswith(f"{base_current}_"):
                return
            suffix = current[len(base_current):]
            schedule_entity = f"{base_schedule}{suffix}"
            if (
                schedule_entity not in entities
                and self.hass.states.get(schedule_entity) is not None
            ):
                entities.append(schedule_entity)

        # The legacy Pstryk AIO integration keeps tomorrow in a separate
        # entity.  Preserve the numeric suffix when Home Assistant has more
        # than one Pstryk entry (for example ``..._pradu_2``).
        append_schedule(pstryk_current, pstryk_tomorrow)

        # The current-price entities of the unified-metrics integration expose
        # only today's rows in ``All prices``.  The optional JSON sensor is the
        # authoritative 48-hour schedule and contains tomorrow's morning too.
        modern_schedule = (
            MODERN_PSTRYK_BUY_PRICE_SCHEDULE_SENSOR
            if key == CONF_BUY_PRICE_SENSOR
            else MODERN_PSTRYK_SELL_PRICE_SCHEDULE_SENSOR
        )
        append_schedule(modern_current, modern_schedule)
        return entities

    @staticmethod
    def _entity_id_list(entity_ids: str | list[str] | tuple[str, ...] | None) -> list[str]:
        if not entity_ids:
            return []
        if isinstance(entity_ids, str):
            return [entity_ids]
        return [str(entity_id) for entity_id in entity_ids if entity_id]

    def _state_float_by_entity(self, entity_id: str | None, default: float = 0.0) -> float:
        if not entity_id:
            return default

        state = self.hass.states.get(entity_id)
        if state is None:
            return default

        raw = state.state
        if raw in (None, "", "unknown", "unavailable"):
            return default

        value = self._as_float(raw, default)
        unit = str(state.attributes.get("unit_of_measurement", "")).strip().lower()
        power_multiplier = {"w": 1.0, "kw": 1000.0, "mw": 1_000_000.0}.get(unit)
        if value is not None and power_multiplier is not None:
            return float(value) * power_multiplier
        return value

    def _state_float_by_key(self, key: str, default: float = 0.0) -> float:
        return self._state_float_by_entity(self._conf_value(key), default)

    def _pv_forecast_inputs(self) -> tuple[float | None, float | None, str, dict[str, Any]]:
        """Distinguish a valid 0 kWh from missing data without changing the fallback."""
        sources = {}
        values = []
        for day, key in (
            ("today", CONF_PV_FORECAST_TODAY_SENSOR),
            ("tomorrow", CONF_PV_FORECAST_TOMORROW_SENSOR),
        ):
            entity_id = self._conf_value(key)
            value = self._state_float_by_entity(entity_id, None)
            if value is not None and (not math.isfinite(value) or value < 0):
                value = None
            sources[f"{day}_entity"] = entity_id or None
            sources[f"{day}_available"] = value is not None
            values.append(value)
        if all(value is not None for value in values):
            status = "OK"
        elif any(value is not None for value in values):
            status = "CZĘŚCIOWA"
        elif sources["today_entity"] or sources["tomorrow_entity"]:
            status = "NIEDOSTĘPNA"
        else:
            status = "NIESKONFIGUROWANA"
        return values[0], values[1], status, sources

    def _state_text_by_entity(self, entity_id: str, default: str) -> str:
        state = self.hass.states.get(entity_id)
        if state is None:
            return default

        text = str(state.state or "").strip()
        if not text or text.lower() in ("unknown", "unavailable", "none", "null"):
            return default

        return text

    def _as_float(self, value: Any, default: float | None = None) -> float | None:
        if isinstance(value, bool):
            return default

        if isinstance(value, (int, float)):
            return float(value)

        try:
            text = str(value).strip()
            text = text.replace(",", ".")
            text = text.replace("PLN/kWh", "")
            text = text.replace("zł/kWh", "")
            text = text.replace("zl/kWh", "")
            text = text.replace("PLN", "")
            text = text.replace("zł", "")
            text = text.replace(" ", "")
            return float(text)
        except Exception:
            return default

    def _parse_dt(self, value: Any) -> datetime | None:
        if value is None:
            return None

        if isinstance(value, datetime):
            dt = value
        else:
            if isinstance(value, (int, float)):
                try:
                    if value > 1000000000:
                        dt = datetime.fromtimestamp(value, dt_util.DEFAULT_TIME_ZONE)
                    else:
                        return None
                except Exception:
                    return None
            else:
                text = str(value).strip()
                dt = dt_util.parse_datetime(text)
                if dt is None:
                    return None

        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=dt_util.DEFAULT_TIME_ZONE)

        return dt_util.as_local(dt)

    def _fmt_dt_hour(self, dt: datetime | None) -> str:
        if dt is None:
            return "-"
        try:
            return dt_util.as_local(dt).strftime("%H:%M")
        except Exception:
            return "-"

    def _extract_price_points(self, obj: Any, points: list[dict[str, Any]]) -> None:
        if isinstance(obj, dict):
            for key, val in obj.items():
                dt_from_key = self._parse_dt(key)
                price_from_val = self._as_float(val, None)

                if dt_from_key is not None and price_from_val is not None:
                    points.append({"dt": dt_from_key, "price": price_from_val})

            dt_candidate = None
            price_candidate = None

            for key, val in obj.items():
                key_l = str(key).lower()

                if (
                    key_l in ("time", "datetime", "date", "start", "start_time", "from", "valid_from", "hour", "timestamp")
                    or "time" in key_l
                    or "date" in key_l
                    or "start" in key_l
                    or "from" == key_l
                ):
                    parsed = self._parse_dt(val)
                    if parsed is not None:
                        dt_candidate = parsed

                if (
                    key_l in ("price", "value", "total", "rate", "amount", "cena")
                    or "price" in key_l
                    or "cena" in key_l
                ):
                    # Pstryk exposes daily averages next to data_timestamp.
                    # That metadata pair is not an hourly price point and must
                    # never replace the current price from today_prices.
                    if any(marker in key_l for marker in ("average", "avg", "mean", "srednia", "średnia")):
                        continue
                    parsed_price = self._as_float(val, None)
                    if parsed_price is not None:
                        price_candidate = parsed_price

            if dt_candidate is not None and price_candidate is not None:
                points.append({"dt": dt_candidate, "price": price_candidate})

            for val in obj.values():
                self._extract_price_points(val, points)

        elif isinstance(obj, list):
            for item in obj:
                self._extract_price_points(item, points)

    def _price_stats_from_entity(self, entity_id: str | list[str] | tuple[str, ...] | None, current_price: float) -> dict[str, Any]:
        now = dt_util.now()
        horizon_end = now + timedelta(hours=24)
        current_hour_start = now.replace(minute=0, second=0, microsecond=0)
        current_hour_end = current_hour_start + timedelta(hours=1)

        raw_points: list[dict[str, Any]] = []

        for price_entity_id in self._entity_id_list(entity_id):
            state = self.hass.states.get(price_entity_id)
            if state is not None:
                self._extract_price_points(dict(state.attributes), raw_points)

        by_minute: dict[str, dict[str, Any]] = {}
        current_hour_points: list[dict[str, Any]] = []

        for item in raw_points:
            dt = item.get("dt")
            price = self._as_float(item.get("price"), None)

            if dt is None or price is None:
                continue

            if price < -5 or price > 5:
                continue

            local_dt = dt_util.as_local(dt)

            if current_hour_start <= local_dt < current_hour_end:
                current_hour_points.append({"dt": local_dt, "price": float(price)})

            # Keep the whole current hour. Hourly schedules usually expose the
            # price at HH:00, which must remain valid until HH:59.
            if local_dt < current_hour_start:
                continue

            if local_dt > horizon_end:
                continue

            key = local_dt.strftime("%Y-%m-%d %H:%M")
            by_minute[key] = {"dt": local_dt, "price": float(price)}

        schedule_current = None
        if current_hour_points:
            started = [x for x in current_hour_points if x["dt"] <= now]
            schedule_current = max(
                started or current_hour_points,
                key=lambda x: x["dt"] if started else -x["dt"].timestamp(),
            )

        effective_current_price = (
            float(schedule_current["price"])
            if schedule_current is not None
            else float(current_price)
        )
        current_price_source = "harmonogram bieżącej godziny" if schedule_current else "stan sensora"

        points = sorted(by_minute.values(), key=lambda x: x["dt"])

        if not points:
            return {
                "sell_prices_found": 0,
                "best_sell_price_24h": round(effective_current_price, 3),
                "best_sell_time_24h": "teraz",
                "best_sell_minutes_from_now": 0,
                "next_better_sell_price": 0,
                "next_better_sell_time": "-",
                "sell_now_best": True,
                "sell_now_best_before_morning": True,
                "best_sell_price_before_morning": round(effective_current_price, 3),
                "best_sell_time_before_morning": "teraz",
                "best_sell_minutes_before_morning": 0,
                "sell_price_delta_to_best": 0,
                "effective_sell_price": round(effective_current_price, 3),
                "sell_price_sensor_state": round(current_price, 3),
                "sell_price_source": current_price_source,
                "sell_wait_reason": "Brak harmonogramu cen w atrybutach — używam ceny aktualnej",
            }

        best = max(points, key=lambda x: x["price"])
        best_price = float(best["price"])
        best_time = self._fmt_dt_hour(best["dt"])
        best_minutes_from_now = max(
            0.0,
            (best["dt"] - now).total_seconds() / 60.0,
        )

        morning_deadline = current_hour_start.replace(hour=10)
        if now >= morning_deadline:
            morning_deadline += timedelta(days=1)
        before_morning = [item for item in points if item["dt"] <= morning_deadline]
        if not before_morning:
            before_morning = [{"dt": now, "price": effective_current_price}]
        best_before_morning = max(before_morning, key=lambda x: x["price"])
        best_price_before_morning = float(best_before_morning["price"])
        best_time_before_morning = self._fmt_dt_hour(best_before_morning["dt"])
        best_minutes_before_morning = max(
            0.0,
            (best_before_morning["dt"] - now).total_seconds() / 60.0,
        )

        better_later = [
            x for x in points
            if x["dt"] > now + timedelta(minutes=15)
            and float(x["price"]) > effective_current_price + 0.005
        ]

        if better_later:
            next_better = sorted(better_later, key=lambda x: x["dt"])[0]
            next_better_price = float(next_better["price"])
            next_better_time = self._fmt_dt_hour(next_better["dt"])
        else:
            next_better_price = 0
            next_better_time = "-"

        tolerance = 0.01
        sell_now_best = effective_current_price >= best_price - tolerance
        sell_now_best_before_morning = effective_current_price >= best_price_before_morning - tolerance

        if sell_now_best:
            wait_reason = "Aktualna cena jest najlepsza lub prawie najlepsza w oknie 24h"
        elif next_better_price > 0:
            wait_reason = f"Za chwilę będzie lepsza cena sprzedaży: {next_better_price:.2f} PLN/kWh o {next_better_time}"
        else:
            wait_reason = f"Najlepsza cena sprzedaży w 24h to {best_price:.2f} PLN/kWh o {best_time}"

        return {
            "sell_prices_found": len(points),
            "best_sell_price_24h": round(best_price, 3),
            "best_sell_time_24h": best_time,
            "best_sell_minutes_from_now": round(best_minutes_from_now, 0),
            "next_better_sell_price": round(next_better_price, 3),
            "next_better_sell_time": next_better_time,
            "sell_now_best": bool(sell_now_best),
            "sell_now_best_before_morning": bool(sell_now_best_before_morning),
            "best_sell_price_before_morning": round(best_price_before_morning, 3),
            "best_sell_time_before_morning": best_time_before_morning,
            "best_sell_minutes_before_morning": round(best_minutes_before_morning, 0),
            "sell_price_delta_to_best": round(max(0.0, best_price - effective_current_price), 3),
            "effective_sell_price": round(effective_current_price, 3),
            "sell_price_sensor_state": round(current_price, 3),
            "sell_price_source": current_price_source,
            "sell_wait_reason": wait_reason,
        }

    def _pv_low_price_window_plan(
        self,
        sell_price_entity: str | list[str] | tuple[str, ...] | None,
        current_sell_price: float,
        pv_forecast_today_kwh: float,
        battery_capacity_kwh: float,
        soc: float,
        pv_power_w: float,
        load_power_w: float,
        battery_trade_enabled: bool,
        charge_target_soc: float = 95.0,
        pv_produced_today_kwh: float = 0.0,
    ) -> dict[str, Any]:
        now = dt_util.now()
        local_now = dt_util.as_local(now)
        points: list[dict[str, Any]] = []

        for price_entity_id in self._entity_id_list(sell_price_entity):
            state = self.hass.states.get(price_entity_id)
            if state is not None:
                self._extract_price_points(dict(state.attributes), points)

        points.append({"dt": now, "price": current_sell_price})

        hourly: dict[str, dict[str, Any]] = {}

        for item in points:
            dt = item.get("dt")
            price = self._as_float(item.get("price"), None)

            if dt is None or price is None:
                continue

            local_dt = dt_util.as_local(dt)

            if local_dt.date() != local_now.date():
                continue

            if local_dt.hour < 6 or local_dt.hour >= 20:
                continue

            hour_dt = local_dt.replace(minute=0, second=0, microsecond=0)
            key = hour_dt.strftime("%Y-%m-%d %H")
            existing = hourly.get(key)

            if existing is None or float(price) < float(existing["price"]):
                hourly[key] = {
                    "dt": hour_dt,
                    "hour": hour_dt.strftime("%H:00"),
                    "price": float(price),
                }

        target_soc = min(95.0, max(0.0, charge_target_soc))
        missing_stored_kwh = max(
            0.0,
            battery_capacity_kwh * (target_soc - soc) / 100.0,
        )
        charge_efficiency = min(
            1.0,
            max(0.50, self._runtime_float("battery_charge_efficiency_percent", 94.0) / 100.0),
        )
        required_pv_input_kwh = missing_stored_kwh / max(charge_efficiency, 0.01)

        remaining_pv_forecast_kwh = max(
            0.0,
            pv_forecast_today_kwh - max(0.0, pv_produced_today_kwh),
        )
        current_hour_start = local_now.replace(minute=0, second=0, microsecond=0)
        future_hours = [
            dict(item)
            for item in hourly.values()
            if item["dt"] >= current_hour_start
        ]

        # Rozdziel pozostałą prognozę PV na przyszłe godziny według wysokości
        # słońca. Dzięki temu tania godzina po zachodzie nie jest wybierana jako
        # okno ładowania z PV.
        latitude = self._as_float(getattr(self.hass.config, "latitude", 52.0), 52.0) or 52.0
        latitude_rad = math.radians(latitude)
        total_solar_weight = 0.0

        for item in future_hours:
            hour_dt = item["dt"]
            day = int(hour_dt.timetuple().tm_yday)
            hour_midpoint = float(hour_dt.hour) + 0.5
            declination_rad = math.radians(
                23.45 * math.sin(math.radians(360.0 * (284.0 + day) / 365.0))
            )
            hour_angle_rad = math.radians(15.0 * (hour_midpoint - 12.0))
            sin_elevation = (
                math.sin(latitude_rad) * math.sin(declination_rad)
                + math.cos(latitude_rad) * math.cos(declination_rad) * math.cos(hour_angle_rad)
            )
            duration = (
                max(0.05, (60.0 - float(local_now.minute)) / 60.0)
                if hour_dt == current_hour_start
                else 1.0
            )
            solar_weight = max(0.0, sin_elevation) ** 1.25 * duration
            item["duration"] = duration
            item["solar_weight"] = solar_weight
            total_solar_weight += solar_weight

        forecast_surplus_for_charge_kwh = 0.0
        for item in future_hours:
            predicted_pv_kwh = (
                remaining_pv_forecast_kwh
                * float(item["solar_weight"])
                / max(total_solar_weight, 0.0001)
            )
            predicted_load_kwh = (
                max(250.0, load_power_w) * float(item["duration"]) / 1000.0
            )
            predicted_surplus_kwh = max(0.0, predicted_pv_kwh - predicted_load_kwh)
            item["predicted_surplus_kwh"] = predicted_surplus_kwh
            forecast_surplus_for_charge_kwh += predicted_surplus_kwh

        required_with_buffer_kwh = required_pv_input_kwh * 1.15 + 0.25
        forecast_covers_target = bool(
            required_pv_input_kwh <= 0.05
            or forecast_surplus_for_charge_kwh >= required_with_buffer_kwh
        )
        charge_candidates = sorted(
            (
                item for item in future_hours
                if float(item.get("predicted_surplus_kwh", 0.0)) >= 0.10
            ),
            key=lambda item: (float(item["price"]), item["dt"]),
        )
        selected_by_price: list[dict[str, Any]] = []
        planned_charge_kwh = 0.0

        if required_pv_input_kwh > 0.05:
            for item in charge_candidates:
                selected_by_price.append(item)
                planned_charge_kwh += float(item.get("predicted_surplus_kwh", 0.0))
                if planned_charge_kwh >= required_with_buffer_kwh:
                    break

        selected = sorted(selected_by_price, key=lambda item: item["dt"])
        required_hours = len(selected)
        schedule_covers_target = bool(
            required_pv_input_kwh <= 0.05
            or planned_charge_kwh >= required_with_buffer_kwh
        )

        current_key = current_hour_start.strftime("%Y-%m-%d %H")
        selected_keys = {
            item["dt"].strftime("%Y-%m-%d %H")
            for item in selected
        }
        remaining_selected = [
            item for item in selected
            if item["dt"] >= current_hour_start
        ]
        selected_windows_completed = bool(required_hours > 0 and not remaining_selected)

        cheapest_selected_price = min(
            (float(item["price"]) for item in selected),
            default=current_sell_price,
        )
        price_delta = current_sell_price - cheapest_selected_price
        minimum_shift_delta = max(
            0.0,
            self._runtime_float("economic_pv_shift_min_price_delta", 0.03),
        )

        active = bool(
            battery_trade_enabled
            and forecast_covers_target
            and required_hours > 0
            and schedule_covers_target
            and remaining_selected
        )
        charge_now = bool(active and current_key in selected_keys and soc < target_soc)
        pv_surplus_w = max(0.0, pv_power_w - load_power_w)
        export_now = bool(
            active
            and not charge_now
            and pv_surplus_w > 500.0
            and price_delta >= minimum_shift_delta
        )

        all_windows = ", ".join(
            f"{item['hour']} ({item['price']:.3f} PLN/kWh)"
            for item in selected
        ) or "brak harmonogramu"
        windows = ", ".join(
            f"{item['hour']} ({item['price']:.3f} PLN/kWh)"
            for item in remaining_selected
        ) or "brak pozostałych okien"

        if not battery_trade_enabled:
            status = "WYŁĄCZONE"
            reason = "Tryb handlu baterią jest wyłączony."
        elif required_pv_input_kwh <= 0.05:
            status = "CEL OSIĄGNIĘTY"
            reason = (
                f"Magazyn osiągnął cel {target_soc:.0f}%. Nadwyżka PV nie musi już uzupełniać celu."
            )
        elif not forecast_covers_target:
            status = "NIEAKTYWNE"
            reason = (
                f"Prognozowana pozostała nadwyżka PV {forecast_surplus_for_charge_kwh:.1f} kWh "
                f"nie gwarantuje późniejszego uzupełnienia brakujących {required_pv_input_kwh:.1f} kWh."
            )
        elif not schedule_covers_target:
            status = "BRAK CEN"
            reason = "Brak wystarczających przyszłych godzin z prognozowaną nadwyżką PV i ceną sprzedaży."
        elif selected_windows_completed:
            status = "ZAKOŃCZONE"
            reason = (
                f"Wybrane najgorsze godziny ({all_windows}) już się zakończyły. "
                "Strategia nie blokuje teraz sprzedaży magazynu."
            )
        elif charge_now:
            status = "ŁADOWANIE W TANIM OKNIE"
            reason = (
                f"To wybrana tania godzina sprzedaży. Nadwyżka PV uzupełnia tylko "
                f"brakujące {required_pv_input_kwh:.1f} kWh do celu {target_soc:.0f}%."
            )
        elif export_now:
            status = "EKSPORT PRZED TANIM OKNEM"
            reason = (
                f"Teraz sprzedaż {current_sell_price:.3f} PLN/kWh jest o {price_delta:.3f} PLN/kWh "
                f"lepsza niż wybrane późniejsze okno. Sprzedaję nadwyżkę PV {pv_surplus_w:.0f} W, "
                f"a brakujące {required_pv_input_kwh:.1f} kWh doładuję z PV w godzinach: {windows}."
            )
        else:
            status = "OCZEKIWANIE"
            reason = (
                f"Wybrane godziny ładowania PV: {windows}. Różnica ceny {price_delta:.3f} PLN/kWh "
                f"jest mniejsza niż wymagane {minimum_shift_delta:.3f} PLN/kWh."
            )

        return {
            "active": active,
            "charge_now": charge_now,
            "export_now": export_now,
            "status": status,
            "reason": reason[:240],
            "windows": windows[:240],
            "hours_count": len(selected),
            "windows_completed": selected_windows_completed,
            "target_soc": round(target_soc, 1),
            "pv_surplus_w": round(pv_surplus_w, 0),
            "forecast_kwh": round(pv_forecast_today_kwh, 2),
            "remaining_forecast_kwh": round(remaining_pv_forecast_kwh, 2),
            "forecast_surplus_kwh": round(forecast_surplus_for_charge_kwh, 2),
            "missing_to_target_kwh": round(missing_stored_kwh, 2),
            "required_pv_input_kwh": round(required_pv_input_kwh, 2),
            "planned_charge_kwh": round(planned_charge_kwh, 2),
            "cheapest_selected_price": round(cheapest_selected_price, 3),
            "price_delta": round(price_delta, 3),
        }

    async def _async_set_switch(self, entity_id: str, turn_on: bool, actions: list[str]) -> None:
        state = self.hass.states.get(entity_id)
        if state is None:
            actions.append(f"{entity_id}: brak encji")
            return

        service = "turn_on" if turn_on else "turn_off"

        try:
            await self.hass.services.async_call(
                "switch",
                service,
                {"entity_id": entity_id},
                blocking=True,
            )
            actions.append(f"{entity_id}: {'ON' if turn_on else 'OFF'}")
        except Exception as err:
            _LOGGER.exception("HomeOn inverter switch control failed: %s", entity_id)
            actions.append(f"{entity_id}: BŁĄD {err}")

    async def _async_set_number(self, entity_id: str, value: float, actions: list[str]) -> None:
        state = self.hass.states.get(entity_id)
        if state is None:
            actions.append(f"{entity_id}: brak encji")
            return

        min_v = self._as_float(state.attributes.get("min"), None)
        max_v = self._as_float(state.attributes.get("max"), None)

        final_value = float(value)

        if min_v is not None:
            final_value = max(final_value, float(min_v))

        if max_v is not None:
            final_value = min(final_value, float(max_v))

        try:
            await self.hass.services.async_call(
                "number",
                "set_value",
                {
                    "entity_id": entity_id,
                    "value": final_value,
                },
                blocking=True,
            )
            actions.append(f"{entity_id}: {final_value:g}")
        except Exception as err:
            _LOGGER.exception("HomeOn inverter number control failed: %s", entity_id)
            actions.append(f"{entity_id}: BŁĄD {err}")


    async def _async_set_select(self, entity_id: str, option: str, actions: list[str]) -> None:
        state = self.hass.states.get(entity_id)
        if state is None:
            actions.append(f"{entity_id}: brak encji")
            return

        wanted = str(option or "").strip()
        options = state.attributes.get("options") or []

        final_option = wanted
        for opt in options:
            if str(opt).strip().lower() == wanted.lower():
                final_option = str(opt)
                break

        if options and final_option not in [str(x) for x in options]:
            actions.append(f"{entity_id}: BŁĄD opcja '{wanted}' nie istnieje. Dostępne: {', '.join(map(str, options))}")
            return

        try:
            await self.hass.services.async_call(
                "select",
                "select_option",
                {
                    "entity_id": entity_id,
                    "option": final_option,
                },
                blocking=True,
            )
            actions.append(f"{entity_id}: {final_option}")
        except Exception as err:
            _LOGGER.exception("HomeOn inverter select control failed: %s", entity_id)
            actions.append(f"{entity_id}: BŁĄD {err}")


    def _price_points_for_entity(
        self,
        entity_id: str | list[str] | tuple[str, ...] | None,
        current_price: float,
        horizon_hours: int = 24,
    ) -> list[dict[str, Any]]:
        now = dt_util.now()
        horizon_end = now + timedelta(hours=horizon_hours)

        raw_points: list[dict[str, Any]] = []

        for price_entity_id in self._entity_id_list(entity_id):
            state = self.hass.states.get(price_entity_id)
            if state is not None:
                self._extract_price_points(dict(state.attributes), raw_points)

        by_minute: dict[str, dict[str, Any]] = {}

        for item in raw_points:
            dt = item.get("dt")
            price = self._as_float(item.get("price"), None)

            if dt is None or price is None:
                continue

            if price < -5 or price > 5:
                continue

            if dt < now - timedelta(minutes=20):
                continue

            if dt > horizon_end:
                continue

            key = dt.strftime("%Y-%m-%d %H:%M")
            by_minute[key] = {"dt": dt, "price": float(price)}

        if current_price is not None:
            key = now.strftime("%Y-%m-%d %H:%M")
            by_minute[key] = {"dt": now, "price": float(current_price)}

        return sorted(by_minute.values(), key=lambda x: x["dt"])

    def _grid_savings_plan(
        self,
        price_entity: str | list[str] | tuple[str, ...] | None,
        current_price: float,
        *,
        soc: float,
        capacity_kwh: float,
        floor_soc: float,
        charge_kw: float,
        load_kw: float,
        hourly_profile: dict[str, Any],
        pv_today_kwh: float | None,
        pv_tomorrow_kwh: float | None,
    ) -> list[tuple[GridShiftHour, float]]:
        """Use known buy prices and chronological net load, not a fixed SOC target."""
        now = dt_util.as_local(dt_util.now())
        current_hour = now.replace(minute=0, second=0, microsecond=0)
        start = int(current_hour.timestamp())
        forecast = {now.date(): pv_today_kwh, now.date() + timedelta(days=1): pv_tomorrow_kwh}
        prices: dict[int, list[float]] = {}
        for point in self._price_points_for_entity(price_entity, current_price):
            stamp = point["dt"].timestamp()
            price = point["price"]
            if stamp >= now.timestamp() and math.isfinite(price):
                prices.setdefault(start + int((stamp - start) // 3600) * 3600, []).append(price)

        latitude = self._as_float(getattr(self.hass.config, "latitude", 52.0), 52.0) or 52.0
        latitude_rad = math.radians(latitude)
        timeline = []
        weights: dict[date, float] = {}
        # Include the rest of tomorrow for PV normalization even when the
        # price/charging horizon ends earlier. Never pull later PV into morning.
        for stamp in range(start, start + 49 * 3600, 3600):
            hour = datetime.fromtimestamp(stamp, now.tzinfo)
            day = hour.date()
            if day not in forecast:
                break
            duration = min(1.0, max(0.0, (stamp + 3600 - now.timestamp()) / 3600.0))
            midpoint = hour.hour + 1.0 - duration / 2.0
            declination = math.radians(23.45 * math.sin(math.tau * (284 + hour.timetuple().tm_yday) / 365))
            elevation = (
                math.sin(latitude_rad) * math.sin(declination)
                + math.cos(latitude_rad) * math.cos(declination)
                * math.cos(math.radians(15 * (midpoint - 12)))
            )
            weight = max(0.0, elevation) ** 1.25 * duration
            weights[day] = weights.get(day, 0.0) + weight
            timeline.append((stamp, hour, duration, weight))

        hours: list[GridShiftHour] = []
        for stamp, hour, duration, weight in timeline[:24]:
            day = hour.date()
            pv_kwh = forecast[day]
            if stamp not in prices or pv_kwh is None or not math.isfinite(pv_kwh):
                break  # No economic purchase based on gaps in price or forecast.
            bucket = hourly_profile.get(f"{hour.hour:02d}")
            learned_load_w = self._as_float(bucket.get("avg_load_w"), None) if isinstance(bucket, dict) else None
            expected_load_kw = learned_load_w / 1000.0 if learned_load_w is not None and learned_load_w > 0 else load_kw
            pv_generation = max(0.0, pv_kwh) * weight / max(weights[day], 0.0001)
            hours.append(GridShiftHour(
                hour, max(prices[stamp]), min(prices[stamp]),
                expected_load_kw * duration - pv_generation, duration,
            ))

        allocations = plan_grid_shift(
            hours,
            stored_kwh=capacity_kwh * soc / 100.0,
            floor_kwh=capacity_kwh * floor_soc / 100.0,
            ceiling_kwh=capacity_kwh * 0.95,
            charge_kw=charge_kw,
            charge_efficiency=min(1.0, max(0.5, self._runtime_float("battery_charge_efficiency_percent", 94) / 100)),
            discharge_efficiency=min(1.0, max(0.5, self._runtime_float("battery_discharge_efficiency_percent", 94) / 100)),
            cycle_cost=max(0.0, self._runtime_float("economic_battery_cycle_cost", 0.15)),
        )
        return [(hour, kwh) for hour, kwh in zip(hours, allocations) if kwh > 0.05]

    def _cheap_grid_charge_plan(
        self,
        price_entity: str | list[str] | tuple[str, ...] | None,
        current_price: float,
        soc: float,
        target_soc: float,
        battery_capacity_kwh: float,
        reserve_ready_by_hour: int = 6,
        minimum_soc: float = 0.0,
        expected_net_load_w: float = 0.0,
        hourly_profile: dict[str, Any] | None = None,
        maximum_target_soc: float = 95.0,
        charge_power_limit_kw: float = 0.0,
    ) -> dict[str, Any]:
        """Choose the cheapest hours that finish before the reserve is needed."""
        now = dt_util.now()
        current_hour = now.replace(minute=0, second=0, microsecond=0)
        points = self._price_points_for_entity(price_entity, current_price, horizon_hours=24)

        # A good PV forecast may move the economical charging deadline into
        # the daytime.  The depletion prediction below still inserts an
        # earlier bridge charge when the battery cannot safely wait that long.
        ready_hour = min(18, max(0, int(reserve_ready_by_hour)))
        reserve_deadline = current_hour.replace(hour=ready_hour)
        deadline_missed = now >= reserve_deadline and now.hour < 9
        if now >= reserve_deadline:
            reserve_deadline += timedelta(days=1)

        by_hour: dict[str, dict[str, Any]] = {}
        for point in points:
            point_dt = point.get("dt")
            price = self._as_float(point.get("price"), None)
            if point_dt is None or price is None:
                continue
            hour = dt_util.as_local(point_dt).replace(minute=0, second=0, microsecond=0)
            if hour < current_hour:
                continue
            key = hour.isoformat()
            existing = by_hour.get(key)
            if existing is None or point_dt <= now:
                by_hour[key] = {"dt": hour, "price": float(price)}

        hours = sorted(by_hour.values(), key=lambda item: item["dt"])
        hours_before_reserve = [
            item for item in hours if item["dt"] < reserve_deadline
        ]
        if hours_before_reserve:
            hours = hours_before_reserve
        inverter_power_kw = max(0.5, self._runtime_float("inverter_rated_power_kw", 20.0))
        battery_c_rate = min(2.0, max(0.05, self._runtime_float("battery_max_charge_c_rate", 0.5)))
        battery_charge_limit_kw = max(0.5, battery_capacity_kwh * battery_c_rate)
        estimated_charge_kw = min(inverter_power_kw, battery_charge_limit_kw)
        if charge_power_limit_kw > 0.0:
            estimated_charge_kw = min(estimated_charge_kw, charge_power_limit_kw)

        # Do not wait for the emergency SOC. Estimate how long the battery can
        # supply the home above a small buffer over the inverter minimum and
        # include that consumption in the energy which must be bought before
        # the reserve deadline.  Without it the target was checked against the
        # current SOC only, so a battery still above the morning target at
        # midnight could start charging as late as 04:55.
        profile = hourly_profile if isinstance(hourly_profile, dict) else {}
        predictive_floor_soc = min(95.0, max(minimum_soc + 3.0, minimum_soc))
        usable_before_floor_kwh = max(
            0.0,
            battery_capacity_kwh * (soc - predictive_floor_soc) / 100.0,
        )
        prediction_safety_margin = 1.20
        predicted_steps: list[dict[str, Any]] = []
        cursor = current_hour
        while cursor < reserve_deadline:
            bucket = profile.get(f"{cursor.hour:02d}")
            bucket = bucket if isinstance(bucket, dict) else {}
            profile_load_w = max(
                0.0,
                self._as_float(bucket.get("avg_load_w"), 0.0) or 0.0,
            )
            profile_ct_load_w = max(
                0.0,
                (self._as_float(bucket.get("avg_pv_w"), 0.0) or 0.0)
                + (self._as_float(bucket.get("avg_grid_import_w"), 0.0) or 0.0)
                + (self._as_float(bucket.get("avg_battery_discharge_w"), 0.0) or 0.0)
                - (self._as_float(bucket.get("avg_grid_export_w"), 0.0) or 0.0)
                - (self._as_float(bucket.get("avg_battery_charge_w"), 0.0) or 0.0),
            )
            profile_pv_w = max(
                0.0,
                self._as_float(bucket.get("avg_pv_w"), 0.0) or 0.0,
            )
            learned_net_load_w = max(
                0.0,
                max(profile_load_w, profile_ct_load_w) - profile_pv_w,
            )
            # Close to the inverter floor, a temporarily quiet house must not
            # convince the planner that the battery can safely wait many
            # hours for a cheaper slot. A heat pump or another large receiver
            # can start before then. Use a conservative minimum until the
            # battery has at least 12 percentage points of headroom.
            minimum_prediction_load_w = (
                500.0
                if soc <= predictive_floor_soc + 12.0
                else 200.0
            )
            predicted_net_load_w = max(
                minimum_prediction_load_w,
                expected_net_load_w,
                learned_net_load_w,
            )
            hour_fraction = (
                max(0.0, (60.0 - now.minute) / 60.0)
                if cursor == current_hour
                else 1.0
            )
            step_use_kwh = (
                predicted_net_load_w / 1000.0
                * hour_fraction
                * prediction_safety_margin
            )
            predicted_steps.append({"dt": cursor, "use_kwh": step_use_kwh})
            cursor += timedelta(hours=1)

        predicted_consumption_until_reserve_kwh = sum(
            item["use_kwh"] for item in predicted_steps
        )
        current_energy_kwh = battery_capacity_kwh * soc / 100.0
        target_energy_kwh = battery_capacity_kwh * target_soc / 100.0
        direct_reserve_missing_kwh = max(0.0, target_energy_kwh - current_energy_kwh)
        # Missing the preferred reserve target by a few percent after its
        # deadline is not a reason to buy peak-priced energy. Recover
        # immediately only when the battery is already close to the protected
        # floor; otherwise the normal schedule may wait for cheaper energy or
        # incoming PV.
        recover_missed_reserve_now = bool(
            deadline_missed
            and direct_reserve_missing_kwh > 0.05
            and soc <= predictive_floor_soc + 1.0
        )
        missing_kwh = max(
            0.0,
            target_energy_kwh
            + predicted_consumption_until_reserve_kwh
            - current_energy_kwh,
        )

        predicted_use_kwh = 0.0
        predicted_depletion_deadline = reserve_deadline
        for step in predicted_steps:
            predicted_use_kwh += step["use_kwh"]
            if predicted_use_kwh >= usable_before_floor_kwh:
                predicted_depletion_deadline = step["dt"]
                break

        required_charge_hours = (
            0.0 if missing_kwh <= 0.05 else missing_kwh / estimated_charge_kw
        )
        required_hours = (
            0 if required_charge_hours <= 0.0 else max(1, math.ceil(required_charge_hours))
        )
        deadline_imminent = bool(
            missing_kwh > 0.05
            and reserve_deadline <= now + timedelta(hours=max(0.0, required_charge_hours))
        )

        def _slot_hours(item: dict[str, Any]) -> float:
            if item["dt"] != current_hour:
                return 1.0
            return min(
                1.0,
                max(
                    0.0,
                    ((current_hour + timedelta(hours=1)) - now).total_seconds()
                    / 3600.0,
                ),
            )

        def _slot_capacity_kwh(item: dict[str, Any]) -> float:
            return estimated_charge_kw * _slot_hours(item)

        # Rank by price, but count the real remaining duration of the current
        # hour. At 04:55 this slot can provide only five minutes of charging.
        selected: list[dict[str, Any]] = []
        remaining_kwh = missing_kwh
        for item in sorted(hours, key=lambda candidate: (candidate["price"], candidate["dt"])):
            if remaining_kwh <= 0.05:
                break
            slot_capacity_kwh = _slot_capacity_kwh(item)
            if slot_capacity_kwh <= 0.01:
                continue
            selected.append(item)
            remaining_kwh -= slot_capacity_kwh

        predictive_precharge = False
        first_selected = min(
            (item["dt"] for item in selected),
            default=reserve_deadline,
        )
        if (
            missing_kwh > 0.05
            and hours
            and first_selected > predicted_depletion_deadline
        ):
            survival_hours = [
                item for item in hours
                if item["dt"] <= predicted_depletion_deadline
            ]
            if survival_hours:
                survival_slot = min(
                    survival_hours,
                    key=lambda item: (item["price"], item["dt"]),
                )
                if survival_slot not in selected:
                    selected.append(survival_slot)
                    replaceable = sorted(
                        (
                            item for item in selected
                            if item is not survival_slot
                            and item["dt"] > predicted_depletion_deadline
                        ),
                        key=lambda item: (item["price"], item["dt"]),
                        reverse=True,
                    )
                    for candidate in replaceable:
                        capacity_without_candidate = sum(
                            _slot_capacity_kwh(item)
                            for item in selected
                            if item is not candidate
                        )
                        if capacity_without_candidate + 0.05 >= missing_kwh:
                            selected.remove(candidate)
                            break
                predictive_precharge = True

        prediction_imminent = bool(
            missing_kwh > 0.05
            and predicted_depletion_deadline <= current_hour + timedelta(hours=1)
        )
        available_charge_kwh = sum(_slot_capacity_kwh(item) for item in hours)
        schedule_covers_deadline = bool(hours) and max(
            item["dt"] for item in hours
        ) >= reserve_deadline - timedelta(hours=1)
        schedule_available = bool(hours) and (
            (
                schedule_covers_deadline
                and available_charge_kwh + 0.05 >= missing_kwh
            )
            or recover_missed_reserve_now
            or deadline_imminent
            or predictive_precharge
            or prediction_imminent
        )
        # If the planned readiness time has already passed and the reserve is
        # still missing, recover immediately instead of waiting for another
        # cheap hour later in the day.
        if recover_missed_reserve_now and hours:
            current = next((item for item in hours if item["dt"] == current_hour), None)
            if current is not None and current not in selected:
                selected = [current, *selected[: max(0, required_hours - 1)]]
        selected = sorted(selected, key=lambda item: item["dt"])
        charge_now = bool(
            schedule_available
            and missing_kwh > 0.05
            and any(item["dt"] == current_hour for item in selected)
        )

        windows = ", ".join(
            f"{self._fmt_dt_hour(item['dt'])} ({item['price']:.3f} PLN/kWh)"
            for item in selected
        ) or "brak"
        current_slot = next(
            (item for item in selected if item["dt"] == current_hour),
            None,
        )
        current_slot_charge_kwh = min(
            missing_kwh,
            _slot_capacity_kwh(current_slot) if current_slot is not None else 0.0,
        )
        bridge_charge_only = False
        next_selected = min(
            (item for item in selected if item["dt"] > current_hour),
            key=lambda item: item["dt"],
            default=None,
        )
        if (
            charge_now
            and predictive_precharge
            and current_slot is not None
            and next_selected is not None
            and float(next_selected["price"]) + 0.001 < float(current_slot["price"])
        ):
            # The current, more expensive slot was added only to keep the
            # battery above its floor until a later cheaper slot.  Charging to
            # the full final target here defeats the price plan and previously
            # pushed the battery straight to 95%.
            consumption_until_next_slot_kwh = sum(
                item["use_kwh"]
                for item in predicted_steps
                if item["dt"] < next_selected["dt"]
            )
            floor_energy_kwh = (
                battery_capacity_kwh * predictive_floor_soc / 100.0
            )
            bridge_missing_kwh = max(
                0.0,
                floor_energy_kwh
                + consumption_until_next_slot_kwh
                - current_energy_kwh,
            )
            current_slot_charge_kwh = min(
                current_slot_charge_kwh,
                bridge_missing_kwh,
            )
            bridge_charge_only = True

        grid_charge_target_soc = min(
            max(0.0, min(100.0, maximum_target_soc)),
            max(
                soc,
                soc
                + current_slot_charge_kwh
                / max(battery_capacity_kwh, 0.1)
                * 100.0,
            ),
        )

        return {
            "schedule_available": schedule_available,
            "charge_now": charge_now,
            "required_hours": required_hours,
            "missing_kwh": round(missing_kwh, 2),
            "estimated_charge_kw": round(estimated_charge_kw, 2),
            "inverter_power_kw": round(inverter_power_kw, 2),
            "battery_c_rate": round(battery_c_rate, 2),
            "grid_charge_target_soc": round(grid_charge_target_soc, 1),
            "current_slot_charge_kwh": round(current_slot_charge_kwh, 2),
            "bridge_charge_only": bridge_charge_only,
            "schedule_covers_deadline": schedule_covers_deadline,
            "recover_missed_reserve_now": recover_missed_reserve_now,
            "reserve_ready_by": self._fmt_dt_hour(reserve_deadline),
            "predictive_floor_soc": round(predictive_floor_soc, 1),
            "predicted_depletion_by": self._fmt_dt_hour(predicted_depletion_deadline),
            "predicted_use_before_charge_kwh": round(predicted_use_kwh, 2),
            "predicted_consumption_until_reserve_kwh": round(
                predicted_consumption_until_reserve_kwh,
                2,
            ),
            "predictive_precharge": predictive_precharge,
            "windows": windows,
            "reason": (
                f"Magazyn nie może spaść do poziomu awaryjnego; przewidywana granica "
                f"{predictive_floor_soc:.0f}% około {self._fmt_dt_hour(predicted_depletion_deadline)}. "
                f"Rezerwa ma być gotowa przed {self._fmt_dt_hour(reserve_deadline)}; "
                f"przewidywane zużycie do tego czasu "
                f"{predicted_consumption_until_reserve_kwh:.2f} kWh; "
                f"wybrane godziny: {windows}; do celu brakuje {missing_kwh:.2f} kWh"
                if schedule_available
                else "Brak pełnego harmonogramu Pstryk — używam awaryjnego progu ceny"
            ),
        }

    def _profit_mode_plan(
        self,
        buy_price_entity: str | list[str] | tuple[str, ...] | None,
        sell_price_entity: str | list[str] | tuple[str, ...] | None,
        current_buy_price: float,
        current_sell_price: float,
        soc: float,
        battery_capacity_kwh: float,
        reserve_soc: float,
        pv_forecast_today_kwh: float,
        pv_produced_today_kwh: float,
        expected_daily_consumption_kwh: float,
        consumed_today_kwh: float,
        minimum_soc: float,
        pv_power_w: float,
        load_power_w: float,
        enabled: bool,
        stored_grid_charge_kwh: float = 0.0,
        stored_grid_charge_cost_pln_per_kwh: float = 0.0,
    ) -> dict[str, Any]:
        """Plan one profitable buy/store/sell cycle over the next 24 hours."""
        buy_points = self._price_points_for_entity(
            buy_price_entity, current_buy_price, horizon_hours=24
        )
        sell_points = self._price_points_for_entity(
            sell_price_entity, current_sell_price, horizon_hours=24
        )
        now = dt_util.now()
        best_sell = max(sell_points, key=lambda item: item["price"], default=None)
        eligible_buy_points = [
            item for item in buy_points if item["dt"] > now + timedelta(minutes=20)
        ]
        cheapest = min(eligible_buy_points, key=lambda item: item["price"], default=None)
        cheapest_buy = float(cheapest["price"]) if cheapest else current_buy_price
        best_sell_price = float(best_sell["price"]) if best_sell else current_sell_price
        charge_efficiency = min(
            1.0,
            max(0.50, self._runtime_float("battery_charge_efficiency_percent", 94.0) / 100.0),
        )
        discharge_efficiency = min(
            1.0,
            max(0.50, self._runtime_float("battery_discharge_efficiency_percent", 94.0) / 100.0),
        )
        cycle_cost = max(0.0, self._runtime_float("economic_battery_cycle_cost", 0.15))
        minimum_profit = max(0.0, self._runtime_float("economic_min_arbitrage_profit", 1.0))
        round_trip_efficiency = charge_efficiency * discharge_efficiency
        # Energy sold from the battery does not always have to be bought back
        # from the grid.  First reserve the rest of today's PV forecast for the
        # remaining household demand, then use only the genuine PV surplus to
        # rebuild the battery.  Grid purchase is costed solely for any deficit.
        remaining_pv_kwh = max(0.0, pv_forecast_today_kwh - pv_produced_today_kwh)
        remaining_home_consumption_kwh = max(
            0.0,
            expected_daily_consumption_kwh - consumed_today_kwh,
        )
        pv_surplus_for_refill_kwh = max(
            0.0,
            remaining_pv_kwh - remaining_home_consumption_kwh,
        )
        # When PV is already producing a clear surplus and the remaining,
        # calibrated forecast can rebuild the battery, the daytime trading
        # floor may be lowered to the inverter minimum SOC.  The evening/night
        # reserve remains untouched when either confirmation is missing.
        minimum_trade_soc = max(0.0, minimum_soc)
        maximum_daylight_sale_input_kwh = max(
            0.0,
            battery_capacity_kwh * (soc - minimum_trade_soc) / 100.0,
        )
        maximum_daylight_replacement_kwh = (
            maximum_daylight_sale_input_kwh * discharge_efficiency
            / max(round_trip_efficiency, 0.01)
        )
        local_hour = dt_util.as_local(now).hour
        forecast_refill_allowed = bool(
            6 <= local_hour < 16
            and pv_power_w >= load_power_w + 500.0
            and maximum_daylight_sale_input_kwh > 0.3
            and pv_surplus_for_refill_kwh >= maximum_daylight_replacement_kwh + 0.5
        )
        # A very good sale price may justify deliberately emptying the usable
        # part of the battery and rebuilding it later from the grid.  Compare
        # the complete cycle, not the raw price difference: one battery kWh
        # sold loses discharge efficiency, while replacing it needs additional
        # grid energy because of charge losses.  The cycle-cost setting remains
        # a mandatory part of the buy ceiling.
        current_is_best_sale = bool(
            current_sell_price >= best_sell_price - 0.01
        )
        max_profitable_repurchase_price = max(
            0.0,
            round_trip_efficiency * max(0.0, current_sell_price - cycle_cost),
        )
        grid_refill_allowed = bool(
            cheapest is not None
            and current_is_best_sale
            and cheapest_buy + 0.01 < max_profitable_repurchase_price
        )
        effective_reserve_soc = (
            minimum_trade_soc
            if forecast_refill_allowed or grid_refill_allowed
            else max(0.0, reserve_soc)
        )
        # The energy already stored above the effective protected reserve may
        # be sold now. Replenishment is evaluated only against cheaper hours
        # that are still ahead, never against a price from before the sale.
        stored_energy_above_reserve_kwh = max(
            0.0,
            battery_capacity_kwh * (soc - effective_reserve_soc) / 100.0,
        )
        sale_energy_kwh = stored_energy_above_reserve_kwh * discharge_efficiency
        replacement_input_kwh = sale_energy_kwh / max(round_trip_efficiency, 0.01)
        pv_refill_kwh = min(replacement_input_kwh, pv_surplus_for_refill_kwh)
        grid_repurchase_kwh = max(0.0, replacement_input_kwh - pv_refill_kwh)
        stored_grid_charge_kwh = max(0.0, stored_grid_charge_kwh)
        stored_grid_charge_cost_pln_per_kwh = max(
            0.0,
            stored_grid_charge_cost_pln_per_kwh,
        )
        grid_origin_battery_kwh = min(
            stored_grid_charge_kwh,
            sale_energy_kwh / max(discharge_efficiency, 0.01),
        )
        recorded_acquisition_cost = (
            grid_origin_battery_kwh * stored_grid_charge_cost_pln_per_kwh
        )
        stored_energy_sale_floor = (
            stored_grid_charge_cost_pln_per_kwh / max(discharge_efficiency, 0.01)
            + cycle_cost
            if stored_grid_charge_kwh > 0.1
            else 0.0
        )
        current_good_pv_sale = bool(
            forecast_refill_allowed
            and current_sell_price >= self._runtime_float("economic_good_sell_price", 0.55)
            and current_is_best_sale
        )
        current_good_grid_sale = bool(
            grid_refill_allowed
            and current_sell_price >= self._runtime_float("economic_good_sell_price", 0.55)
        )
        sale_price_used = (
            current_sell_price
            if current_good_pv_sale or current_good_grid_sale
            else best_sell_price
        )
        expected_revenue = sale_energy_kwh * sale_price_used
        expected_purchase_cost = grid_repurchase_kwh * cheapest_buy
        expected_cycle_cost = sale_energy_kwh * cycle_cost
        expected_energy_cost = max(expected_purchase_cost, recorded_acquisition_cost)
        expected_net_profit = expected_revenue - expected_energy_cost - expected_cycle_cost
        profit_per_kwh = (
            expected_net_profit / sale_energy_kwh if sale_energy_kwh > 0.01 else 0.0
        )
        schedule_available = bool(
            len(sell_points) >= 2
            and (cheapest is not None or grid_repurchase_kwh <= 0.01)
        )
        profitable = bool(
            schedule_available
            and profit_per_kwh > 0.0
            and expected_net_profit >= minimum_profit
            and (
                stored_grid_charge_kwh <= 0.1
                or best_sell_price >= stored_energy_sale_floor - 0.01
            )
        )
        sell_now = bool(
            enabled
            and profitable
            and stored_energy_above_reserve_kwh > 0.3
            and (
                current_good_pv_sale
                or current_good_grid_sale
                or current_is_best_sale
            )
            and (
                stored_grid_charge_kwh <= 0.1
                or current_sell_price >= stored_energy_sale_floor - 0.01
            )
        )
        # The actual recharge is armed only after Deye confirms battery export.
        # Learning persists that pending target across restarts; the coordinator
        # then schedules only the cheapest required slots before the next
        # morning.  Merely previewing a sale (including dry-run) cannot start a
        # grid charge.
        prepare_charge = False
        recharge_target_soc = min(95.0, max(effective_reserve_soc, soc))
        if not enabled:
            status = "WYŁĄCZONY"
            reason = "Tryb zarabiania jest wyłączony."
        elif not schedule_available:
            status = "BRAK CEN"
            reason = "Brak pełnego harmonogramu cen zakupu i sprzedaży na 24 godziny."
        elif not profitable:
            status = "NIEOPŁACALNY"
            if stored_grid_charge_kwh > 0.1 and best_sell_price < stored_energy_sale_floor - 0.01:
                reason = (
                    f"Nie sprzedaję energii kupionej z sieci: koszt energii w magazynie "
                    f"{stored_grid_charge_cost_pln_per_kwh:.3f} PLN/kWh, a minimalna opłacalna "
                    f"cena sprzedaży po stratach wynosi {stored_energy_sale_floor:.3f} PLN/kWh."
                )
            else:
                reason = (
                    f"Przewidywany wynik {expected_net_profit:.2f} PLN jest niższy od minimum "
                    f"{minimum_profit:.2f} PLN po zakupie energii, stratach i koszcie baterii."
                )
        elif sell_now:
            status = "SPRZEDAŻ"
            reason = (
                f"Sprzedaję {sale_energy_kwh:.2f} kWh ponad rezerwę {effective_reserve_soc:.0f}% "
                f"po {current_sell_price:.3f} PLN/kWh; PV uzupełni {pv_refill_kwh:.2f} kWh, "
                f"a z sieci trzeba będzie odkupić {grid_repurchase_kwh:.2f} kWh. Zysk netto: "
                f"{expected_net_profit:.2f} PLN."
            )
        elif stored_energy_above_reserve_kwh <= 0.3:
            status = "REZERWA"
            reason = (
                f"SOC {soc:.0f}% nie daje co najmniej 0.3 kWh nad chronioną rezerwą "
                f"{reserve_soc:.0f}%. Nie sprzedaję energii potrzebnej domowi."
            )
        else:
            status = "OCZEKIWANIE"
            reason = (
                f"Cykl jest opłacalny ({expected_net_profit:.2f} PLN netto), ale czekam "
                f"na najlepszą cenę sprzedaży {best_sell_price:.3f} PLN/kWh."
            )
        return {
            "enabled": enabled,
            "profitable": profitable,
            "sell_now": sell_now,
            "prepare_charge": prepare_charge,
            "status": status,
            "reason": reason[:240],
            "cheapest_buy_price": round(cheapest_buy, 3),
            "best_sell_price": round(best_sell_price, 3),
            "profit_per_kwh": round(profit_per_kwh, 3),
            "sale_energy_kwh": round(sale_energy_kwh, 2),
            "reserve_soc": round(effective_reserve_soc, 1),
            "configured_reserve_soc": round(reserve_soc, 1),
            "forecast_refill_allowed": forecast_refill_allowed,
            "current_good_pv_sale": current_good_pv_sale,
            "current_good_grid_sale": current_good_grid_sale,
            "grid_refill_allowed": grid_refill_allowed,
            "max_profitable_repurchase_price": round(max_profitable_repurchase_price, 3),
            "recharge_target_soc": round(recharge_target_soc, 1),
            "expected_revenue": round(expected_revenue, 2),
            "expected_purchase_cost": round(expected_purchase_cost, 2),
            "expected_energy_cost": round(expected_energy_cost, 2),
            "expected_cycle_cost": round(expected_cycle_cost, 2),
            "expected_net_profit": round(expected_net_profit, 2),
            "remaining_pv_kwh": round(remaining_pv_kwh, 2),
            "remaining_home_consumption_kwh": round(remaining_home_consumption_kwh, 2),
            "pv_refill_kwh": round(pv_refill_kwh, 2),
            "grid_repurchase_kwh": round(grid_repurchase_kwh, 2),
            "round_trip_efficiency": round(round_trip_efficiency * 100.0, 1),
            "stored_grid_charge_kwh": round(stored_grid_charge_kwh, 2),
            "stored_grid_charge_cost": round(stored_grid_charge_cost_pln_per_kwh, 3),
            "stored_energy_sale_floor": round(stored_energy_sale_floor, 3),
        }

    def _negative_price_plan(
        self,
        price_entity: str | list[str] | tuple[str, ...] | None,
        price: float,
        sell_price: float,
        soc: float,
        battery_capacity_kwh: float,
        load_power_w: float,
        avg_load_w: float,
        pv_reality: dict[str, Any],
        battery_trade_enabled: bool,
        sell_stats: dict[str, Any],
    ) -> dict[str, Any]:
        now = dt_util.now()
        points = self._price_points_for_entity(price_entity, price, horizon_hours=12)
        prepare_hours = max(
            0.0,
            self._runtime_float("economic_negative_prepare_hours", 6.0),
        )
        minimum_energy_to_free_kwh = max(
            0.0,
            self._runtime_float("economic_min_energy_to_free_kwh", 0.5),
        )
        minimum_sell_price_prepare = self._runtime_float(
            "economic_min_sell_price_prepare",
            0.05,
        )

        negative_points = [
            p for p in points
            if self._as_float(p.get("price"), 999.0) is not None
            and float(p.get("price")) <= 0.0
        ]

        result = {
            "status": "BRAK",
            "start": "-",
            "end": "-",
            "min_price": 0.0,
            "required_free_kwh": 0.0,
            "energy_to_free_kwh": 0.0,
            "target_soc_before": 100.0,
            "prepare_export_w": 0.0,
            "strategy": "Brak ceny ujemnej w najbliższym oknie albo brak harmonogramu cen.",
            "reason": "Nie znaleziono nadchodzącego okna ujemnej ceny sprzedaży.",
            "prepare": False,
            "now": False,
            "sell_block": bool(sell_price <= 0.0),
        }

        if not negative_points:
            if price <= 0.0:
                result.update({
                    "status": "TERAZ",
                    "start": "teraz",
                    "end": "-",
                    "min_price": round(price, 3),
                    "strategy": "Ładuj magazyn przy ujemnej cenie sprzedaży i blokuj eksport.",
                    "reason": "Aktualna cena sprzedaży jest ujemna lub zerowa — priorytetem jest ładowanie magazynu i brak eksportu.",
                    "now": True,
                })
            elif sell_price <= 0.0:
                result.update({
                    "status": "BLOKUJ EKSPORT",
                    "strategy": "Cena sprzedaży jest ujemna — blokuj oddawanie energii do sieci.",
                    "reason": "Cena sprzedaży jest ujemna lub zerowa. HomeOn nie powinien sprzedawać energii z baterii ani wymuszać eksportu.",
                })
            return result

        first = negative_points[0]
        group = [first]
        last = first

        for item in negative_points[1:]:
            try:
                if item["dt"] <= last["dt"] + timedelta(minutes=90):
                    group.append(item)
                    last = item
                else:
                    break
            except Exception:
                break

        start_dt = group[0]["dt"]
        end_dt = group[-1]["dt"] + timedelta(hours=1)
        min_price = min(float(x["price"]) for x in group)

        now_active = bool((price <= 0.0) or (start_dt <= now + timedelta(minutes=10) and end_dt > now))
        hours_to_start = max(0.0, (start_dt - now).total_seconds() / 3600.0)
        duration_h = max(1.0, (end_dt - start_dt).total_seconds() / 3600.0)

        pv_score = max(0.0, min(100.0, self._as_float(pv_reality.get("score"), 0.0) or 0.0)) / 100.0
        pv_kwp = max(0.0, self._as_float(pv_reality.get("installed_kwp"), 0.0) or 0.0)

        expected_pv_window_kwh = max(0.0, pv_kwp * 0.35 * duration_h * max(0.25, pv_score))
        expected_load_window_kwh = max(0.0, max(load_power_w, avg_load_w, 250.0) * duration_h / 1000.0)
        negative_grid_charge_room_kwh = max(0.0, battery_capacity_kwh * 0.18)

        required_free_kwh = expected_pv_window_kwh + negative_grid_charge_room_kwh - expected_load_window_kwh
        required_free_kwh = max(1.0, required_free_kwh)
        required_free_kwh = min(required_free_kwh, max(1.0, battery_capacity_kwh * 0.65))

        current_free_kwh = max(0.0, battery_capacity_kwh * (100.0 - soc) / 100.0)
        energy_to_free_kwh = max(0.0, required_free_kwh - current_free_kwh)

        target_soc_before = 100.0 - (required_free_kwh / max(battery_capacity_kwh, 0.1) * 100.0)
        target_soc_before = max(15.0, min(95.0, target_soc_before))

        prepare_export_w = 0.0
        if hours_to_start > 0.1 and energy_to_free_kwh > 0:
            prepare_export_w = energy_to_free_kwh * 1000.0 / max(0.5, hours_to_start)
            prepare_export_w = max(500.0, min(float(HOMEON_EXPORT_TARGET_W), prepare_export_w))

        best_sell_price = self._as_float(sell_stats.get("best_sell_price_24h"), sell_price) or sell_price
        sell_is_reasonable_now = bool(
            sell_price > minimum_sell_price_prepare
            and sell_price >= best_sell_price - 0.01
        )

        prepare = bool(
            not now_active
            and battery_trade_enabled
            and hours_to_start <= prepare_hours
            and energy_to_free_kwh >= minimum_energy_to_free_kwh
            and soc > target_soc_before + 3.0
            and sell_is_reasonable_now
        )

        if now_active:
            status = "TERAZ"
            strategy = "Cena ujemna trwa teraz — ładuj magazyn i blokuj eksport."
            reason = (
                f"Cena sprzedaży {price:.3f} PLN/kWh. "
                "HomeOn powinien ładować magazyn, blokować sprzedaż i zatrzymać eksport baterii."
            )
        elif prepare:
            status = "PRZYGOTUJ"
            strategy = "Przed ceną ujemną zwolnij miejsce w magazynie, potem ładuj przy cenie ujemnej."
            reason = (
                f"Cena ujemna startuje o {self._fmt_dt_hour(start_dt)}. "
                f"Warto zwolnić około {energy_to_free_kwh:.1f} kWh, cel SOC przed oknem {target_soc_before:.0f}%. "
                "Potem magazyn może przyjąć PV i tanią energię zamiast oddawać ją przy złej cenie."
            )
        else:
            status = "NADCHODZI"
            strategy = "Wykryto cenę ujemną, ale nie ma warunków do wcześniejszej sprzedaży z magazynu."
            if not battery_trade_enabled:
                reason = "Cena ujemna jest w planie, ale tryb handlu baterią jest OFF — HomeOn nie opróżnia magazynu handlowo."
            elif energy_to_free_kwh < minimum_energy_to_free_kwh:
                reason = "Cena ujemna jest w planie, ale w magazynie jest już wystarczająco wolnego miejsca."
            elif sell_price <= minimum_sell_price_prepare:
                reason = "Cena ujemna jest w planie, ale obecna cena sprzedaży jest za niska na opłacalne zwalnianie magazynu."
            else:
                reason = "Cena ujemna jest w planie, ale okno jest za daleko albo SOC nie pozwala na sensowne zwolnienie magazynu."

        result.update({
            "status": status,
            "start": self._fmt_dt_hour(start_dt),
            "end": self._fmt_dt_hour(end_dt),
            "min_price": round(min_price, 3),
            "required_free_kwh": round(required_free_kwh, 2),
            "energy_to_free_kwh": round(energy_to_free_kwh, 2),
            "target_soc_before": round(target_soc_before, 1),
            "prepare_export_w": round(prepare_export_w, 0),
            "strategy": strategy[:240],
            "reason": reason[:240],
            "prepare": prepare,
            "now": now_active,
            "sell_block": bool(sell_price <= 0.0),
        })

        return result

    def _pv_reality_data(self, pv_power_w: float) -> dict[str, Any]:
        pv_kwp = self._runtime_float(CONF_PV_INSTALLED_KWP, 0.0)

        if pv_kwp <= 0:
            return {
                "installed_kwp": 0.0,
                "expected_w": 0.0,
                "score": 0.0,
                "status": "WYŁĄCZONE",
                "lock": False,
                "reason": "Ustaw moc instalacji PV kWp, aby HomeOn oceniał pogodę z realnej produkcji",
            }

        now = dt_util.now()
        lat = self._as_float(getattr(self.hass.config, "latitude", 52.0), 52.0) or 52.0

        day = int(now.timetuple().tm_yday)
        hour = float(now.hour) + float(now.minute) / 60.0

        lat_rad = math.radians(lat)
        decl_rad = math.radians(23.45 * math.sin(math.radians(360.0 * (284.0 + day) / 365.0)))
        hour_angle_rad = math.radians(15.0 * (hour - 12.0))

        sin_elevation = (
            math.sin(lat_rad) * math.sin(decl_rad)
            + math.cos(lat_rad) * math.cos(decl_rad) * math.cos(hour_angle_rad)
        )

        sun_factor = max(0.0, float(sin_elevation))
        expected_w = max(0.0, pv_kwp * 1000.0 * (sun_factor ** 1.25) * 0.88)

        min_eval_w = max(350.0, pv_kwp * 1000.0 * 0.08)

        if expected_w < min_eval_w:
            return {
                "installed_kwp": round(pv_kwp, 2),
                "expected_w": round(expected_w, 0),
                "score": 0.0,
                "status": "NIE OCENIAM",
                "lock": False,
                "reason": f"Słońce jest za nisko albo jest noc. Oczekiwane PV tylko {expected_w:.0f} W",
            }

        ratio = max(0.0, min(1.5, float(pv_power_w or 0.0) / max(expected_w, 1.0)))
        score = max(0.0, min(100.0, ratio * 100.0))

        if score >= 75.0:
            status = "POGODNIE"
            lock = False
            reason = f"PV pracuje bardzo dobrze: {pv_power_w:.0f} W z oczekiwanych {expected_w:.0f} W"
        elif score >= 50.0:
            status = "DOŚĆ DOBRZE"
            lock = False
            reason = f"PV jest OK: {pv_power_w:.0f} W z oczekiwanych {expected_w:.0f} W"
        elif score >= 35.0:
            status = "SŁABIEJ"
            lock = False
            reason = f"PV słabsze od pogody: {pv_power_w:.0f} W z oczekiwanych {expected_w:.0f} W — ostrożnie"
        else:
            status = "SŁABO / ZACHMURZENIE"
            lock = True
            reason = f"PV dużo poniżej oczekiwań: {pv_power_w:.0f} W z oczekiwanych {expected_w:.0f} W — blokuję agresywne rozładowanie"

        return {
            "installed_kwp": round(pv_kwp, 2),
            "expected_w": round(expected_w, 0),
            "score": round(score, 0),
            "status": status,
            "lock": bool(lock),
            "reason": reason[:240],
        }

    async def _async_apply_inverter_control(self, data: dict[str, Any]) -> dict[str, Any]:
        store = self.hass.data.get(DOMAIN, {}).get(self.entry.entry_id, {})

        enabled = bool(store.get("enabled", True))
        dry_run = bool(store.get("dry_run", True))

        # These values are configuration/runtime diagnostics, so they are known
        # even when inverter control exits early.  Populate them before any guard
        # to avoid misleading `unknown` states while control or battery trading
        # is intentionally disabled.
        data["deye_driver_safety_status"] = "IDLE"
        data["deye_driver_block_reason"] = "Sterowanie falownikiem nie zostało uruchomione"
        data["deye_driver_min_interval_seconds"] = round(
            max(0.0, self._runtime_float("deye_min_command_interval_seconds", 120.0)),
            0,
        )
        data["deye_driver_max_changes_per_run"] = round(
            max(1.0, self._runtime_float("deye_max_changes_per_run", 6.0)),
            0,
        )
        data["deye_driver_changed_count_runtime"] = 0
        data["deye_driver_last_control_hash"] = "Brak planu"
        data["deye_command_confirmation"] = "IDLE"
        data["deye_command_confirmation_reason"] = "Nie wysłano komend Deye"

        inverter_control = bool(store.get("inverter_control", False))
        mode = str(data.get("mode", "NORMAL"))

        def conf_entity(key: str, default: str) -> str:
            text = str(self._conf_value(key, default) or "").strip()
            return text if text else default

        inverter_grid_charging = conf_entity(CONF_INVERTER_GRID_CHARGING_SWITCH, INVERTER_GRID_CHARGING)
        inverter_export_surplus = conf_entity(CONF_INVERTER_EXPORT_SURPLUS_SWITCH, INVERTER_EXPORT_SURPLUS)
        inverter_max_charge_current = conf_entity(CONF_INVERTER_MAX_CHARGE_CURRENT_NUMBER, INVERTER_MAX_CHARGE_CURRENT)
        inverter_max_discharge_current = conf_entity(CONF_INVERTER_MAX_DISCHARGE_CURRENT_NUMBER, INVERTER_MAX_DISCHARGE_CURRENT)
        inverter_work_mode_select = conf_entity(CONF_INVERTER_WORK_MODE_SELECT, DEFAULT_INVERTER_WORK_MODE_SELECT)
        inverter_work_mode_sell_option = conf_entity(CONF_INVERTER_WORK_MODE_SELL_OPTION, DEFAULT_INVERTER_WORK_MODE_SELL_OPTION)
        inverter_work_mode_pv_charge_option = conf_entity(CONF_INVERTER_WORK_MODE_PV_CHARGE_OPTION, DEFAULT_INVERTER_WORK_MODE_PV_CHARGE_OPTION)
        if (
            self.hass.states.get(inverter_grid_charging) is None
            and self.hass.states.get("switch.ss_grid_charge_enabled") is not None
        ):
            inverter_grid_charging = "switch.ss_grid_charge_enabled"
        installation_type = str(data.get("installation_type", DEFAULT_INSTALLATION_TYPE)).lower()
        if (
            installation_type == INSTALLATION_TYPE_LOAD
            and inverter_work_mode_pv_charge_option == DEFAULT_INVERTER_WORK_MODE_PV_CHARGE_OPTION
        ):
            inverter_work_mode_pv_charge_option = DEFAULT_INVERTER_WORK_MODE_LOAD_OPTION
        elif (
            installation_type != INSTALLATION_TYPE_LOAD
            and inverter_work_mode_pv_charge_option == DEFAULT_INVERTER_WORK_MODE_LOAD_OPTION
        ):
            inverter_work_mode_pv_charge_option = DEFAULT_INVERTER_WORK_MODE_PV_CHARGE_OPTION
        inverter_work_mode_state = self.hass.states.get(inverter_work_mode_select)
        inverter_work_mode_current = str(inverter_work_mode_state.state) if inverter_work_mode_state is not None else "BRAK_ENCJI"

        inverter_export_target_w = self._runtime_float("inverter_export_target_w", HOMEON_EXPORT_TARGET_W)
        inverter_charge_current_a = self._runtime_float("inverter_charge_current_a", HOMEON_CHARGE_CURRENT_A)
        inverter_discharge_current_a = self._runtime_float("inverter_discharge_current_a", HOMEON_DISCHARGE_CURRENT_A)
        inverter_safe_discharge_current_a = self._runtime_float("inverter_safe_discharge_current_a", HOMEON_SAFE_DISCHARGE_CURRENT_A)
        current_soc = float(self._as_float(data.get("soc"), 0.0) or 0.0)
        minimum_soc = float(self._as_float(data.get("min_soc"), 0.0) or 0.0)
        night_self_use_active = bool(data.get("night_self_use_active", False))
        monthly_full_charge_mode = mode in {
            "MONTHLY_FULL_CHARGE",
            "MONTHLY_FULL_CHARGE_PV",
        }
        battery_voltage_low_lock = str(data.get("battery_voltage_low_lock", "OFF")) == "ON"
        battery_voltage_high_lock = str(data.get("battery_voltage_high_lock", "OFF")) == "ON"
        battery_voltage_low_mode = mode == "BATTERY_VOLTAGE_LOW"
        full_soc_charge_lock = bool(getattr(self, "_homeon_full_soc_charge_lock", False))
        if current_soc >= 95.0:
            full_soc_charge_lock = True
        elif current_soc <= 90.0:
            full_soc_charge_lock = False
        self._homeon_full_soc_charge_lock = full_soc_charge_lock
        data["inverter_full_soc_charge_lock"] = "ON" if full_soc_charge_lock else "OFF"

        plan_safe_export_limit_w = self._as_float(data.get("plan_safe_export_limit_w"), inverter_export_target_w)
        plan_safe_to_sell_kwh = self._as_float(data.get("plan_safe_to_sell_kwh"), 0.0)
        safe_export_limit_w = min(inverter_export_target_w, max(0.0, float(plan_safe_export_limit_w or 0.0)))
        pv_export_opportunity = str(data.get("economic_pv_export_opportunity", "OFF")).upper() == "ON"
        pv_export_surplus_w = max(
            0.0,
            float(self._as_float(data.get("pv_power"), 0.0) or 0.0)
            - float(self._as_float(data.get("load_power"), 0.0) or 0.0),
        )

        if pv_export_opportunity and pv_export_surplus_w > 500.0:
            safe_export_limit_w = min(
                inverter_export_target_w,
                max(500.0, pv_export_surplus_w),
            )

        # Zero Export To CT lets Deye manage home, battery and PV. Sell Solar
        # permits surplus PV export. Its power setting belongs to Deye/the user
        # and is not changed in this mode. Export First is reserved for battery trading.
        sell_price_for_inverter = float(self._as_float(data.get("sell_price"), 0.0) or 0.0)
        sell_solar_allowed = sell_price_for_inverter > 0.0
        sell_solar_limit_w = inverter_export_target_w if sell_solar_allowed else 0.0

        # Waiting for a better selling price must not freeze household
        # self-consumption at the dynamic reserve.  The strategy selects the
        # explicit WEATHER_HOLD_RESERVE mode when that reserve really needs to
        # be protected; otherwise TOU returns to the inverter minimum SOC.
        weather_lock = mode == "WEATHER_HOLD_RESERVE"

        data["inverter_control_enabled"] = inverter_control
        data["inverter_control_dry_run"] = "ON" if dry_run else "OFF"
        data["inverter_control_config_source"] = "Konfiguracja integracji"
        data["inverter_control_executor_mode"] = mode
        data["inverter_control_safe_export_limit_w"] = round(safe_export_limit_w, 0)
        data["inverter_control_safe_to_sell_kwh"] = round(plan_safe_to_sell_kwh, 2)
        data["inverter_control_weather_lock"] = "ON" if weather_lock else "OFF"
        data["inverter_sell_solar_allowed"] = "ON" if sell_solar_allowed else "OFF"
        data["inverter_sell_solar_limit_w"] = round(sell_solar_limit_w, 0)

        data["inverter_entity_grid_charging"] = inverter_grid_charging
        data["inverter_entity_export_surplus"] = inverter_export_surplus
        data["inverter_entity_max_charge_current"] = inverter_max_charge_current
        data["inverter_entity_max_discharge_current"] = inverter_max_discharge_current
        data["inverter_entity_work_mode"] = inverter_work_mode_select
        data["inverter_work_mode_current"] = inverter_work_mode_current
        data["inverter_work_mode_target"] = "bez zmiany"
        data["inverter_work_mode_sell_option"] = inverter_work_mode_sell_option

        data["inverter_deye_command_count"] = 0
        data["inverter_deye_changed_count"] = 0
        data["inverter_deye_unchanged_count"] = 0
        data["inverter_deye_plan"] = "Brak komend"
        data["inverter_deye_current_states"] = "Brak komend"
        data["inverter_deye_changes"] = "Brak komend"
        data["inverter_deye_changed_only"] = "Brak realnych zmian"
        data["inverter_deye_services"] = "Brak usług HA"
        data["inverter_deye_test_mode"] = "OFF"

        def _time_minutes(value: Any) -> int | None:
            """Parse both Solarman H:MM and standard HA HH:MM values."""
            text = str(value or "").strip()
            try:
                parts = text.split(":")
                if len(parts) < 2:
                    return None
                hour = int(parts[0])
                minute = int(parts[1])
                if 0 <= hour <= 23 and 0 <= minute <= 59:
                    return hour * 60 + minute
            except (TypeError, ValueError):
                return None
            return None

        tou_profiles: tuple[dict[str, Any], ...] = (
            {
                "name": "DEYE / SUNSYNK",
                "timer_select": "select.inverter_time_of_use",
                "slots": {
                    slot: {
                        "time": f"time.inverter_program_{slot}_time",
                        "charging": f"select.inverter_program_{slot}_charging",
                        "soc": f"number.inverter_program_{slot}_soc",
                    }
                    for slot in range(1, 7)
                },
            },
            {
                "name": "SOLARMAN SS",
                "timer_switch": "switch.ss_use_timer",
                "slots": {
                    slot: {
                        "time": f"select.ss_prog{slot}_time",
                        "charging": f"select.ss_prog{slot}_charge",
                        "soc": f"number.ss_prog{slot}_capacity",
                    }
                    for slot in range(1, 7)
                },
            },
        )

        def _tou_profile_score(profile: dict[str, Any]) -> tuple[int, int, int]:
            valid_times = 0
            complete_slots = 0
            present_entities = 0
            for entities in profile["slots"].values():
                time_state = self.hass.states.get(entities["time"])
                charging_state = self.hass.states.get(entities["charging"])
                soc_state = self.hass.states.get(entities["soc"])
                present = (time_state is not None, charging_state is not None, soc_state is not None)
                present_entities += sum(present)
                if time_state is not None and _time_minutes(time_state.state) is not None:
                    valid_times += 1
                if all(present):
                    complete_slots += 1
            return valid_times, complete_slots, present_entities

        tou_profile = max(tou_profiles, key=_tou_profile_score)
        tou_profile_score = _tou_profile_score(tou_profile)
        tou_slots: dict[int, dict[str, str]] = tou_profile["slots"]
        tou_use_timer_switch = str(tou_profile.get("timer_switch") or "")
        if tou_use_timer_switch and self.hass.states.get(tou_use_timer_switch) is None:
            tou_use_timer_switch = ""
        tou_use_timer_entity = tou_use_timer_switch
        # A calendar selector is not a switch. Read it for the matching
        # program profile without replacing the user's weekly schedule.
        tou_timer_select = tou_profile.get("timer_select")
        if (
            tou_profile_score[0] > 0
            and not tou_use_timer_entity
            and tou_timer_select
            and self.hass.states.get(tou_timer_select) is not None
        ):
            tou_use_timer_entity = tou_timer_select

        def _active_tou_slot() -> int | None:
            """Return the slot with the latest configured start before now."""
            now_local = dt_util.as_local(dt_util.now())
            now_minutes = now_local.hour * 60 + now_local.minute
            configured: list[tuple[int, int]] = []
            for slot, entities in tou_slots.items():
                state = self.hass.states.get(entities["time"])
                start_minutes = _time_minutes(state.state if state is not None else None)
                if start_minutes is not None:
                    configured.append((slot, start_minutes))
            if not configured:
                return None
            started = [
                (slot, start_minutes)
                for slot, start_minutes in configured
                if start_minutes <= now_minutes
            ]
            if started:
                return max(started, key=lambda item: (item[1], item[0]))[0]
            # Before the first start after midnight, the final period from the
            # preceding day remains active.
            return max(configured, key=lambda item: (item[1], item[0]))[0]

        tou_active_slot = _active_tou_slot()
        active_tou_entities = tou_slots.get(tou_active_slot or 0, {})
        active_tou_time_entity = str(active_tou_entities.get("time", ""))
        active_tou_charging_entity = str(active_tou_entities.get("charging", ""))
        active_tou_soc_entity = str(active_tou_entities.get("soc", ""))
        active_tou_time_state = (
            self.hass.states.get(active_tou_time_entity)
            if active_tou_time_entity
            else None
        )
        active_tou_soc_state = (
            self.hass.states.get(active_tou_soc_entity)
            if active_tou_soc_entity
            else None
        )
        active_tou_soc = self._as_float(
            active_tou_soc_state.state if active_tou_soc_state is not None else None,
            None,
        )
        tou_use_timer_state = (
            self.hass.states.get(tou_use_timer_entity)
            if tou_use_timer_entity
            else None
        )

        data["inverter_tou_profile"] = (
            str(tou_profile["name"])
            if tou_profile_score[0] > 0
            else "NIE ROZPOZNANO"
        )
        data["inverter_tou_active_slot"] = tou_active_slot or 0
        data["inverter_tou_active_start"] = (
            str(active_tou_time_state.state)
            if active_tou_time_state is not None
            else "BRAK"
        )
        data["inverter_tou_time_entity"] = active_tou_time_entity or "BRAK"
        data["inverter_tou_charging_entity"] = active_tou_charging_entity or "BRAK"
        data["inverter_tou_soc_entity"] = active_tou_soc_entity or "BRAK"
        data["inverter_tou_current_soc"] = (
            round(float(active_tou_soc), 0)
            if active_tou_soc is not None
            else 0.0
        )
        data["inverter_tou_target_soc"] = data["inverter_tou_current_soc"]
        data["inverter_tou_use_timer_entity"] = tou_use_timer_entity or "BRAK"
        data["inverter_tou_use_timer_state"] = (
            str(tou_use_timer_state.state)
            if tou_use_timer_state is not None
            else "BRAK ENCJI"
        )
        data["inverter_tou_control_status"] = (
            "ODCZYT AKTYWNY — STEROWANIE WYŁĄCZONE"
            if tou_active_slot is not None
            else "BRAK POPRAWNYCH GODZIN TIME OF USE"
        )

        if not enabled:
            data["deye_driver_safety_status"] = "DISABLED"
            data["deye_driver_block_reason"] = "HomeOn jest wyłączony"
            data["inverter_control_action"] = "HomeOn wyłączony — nie steruję falownikiem"
            data["inverter_control_last_result"] = "OFF"
            data["inverter_control_last_run"] = dt_util.now().strftime("%Y-%m-%d %H:%M:%S")
            return data

        if not inverter_control:
            data["deye_driver_safety_status"] = "DISABLED"
            data["deye_driver_block_reason"] = "Sterowanie falownikiem jest wyłączone"
            data["inverter_control_action"] = "Sterowanie falownikiem wyłączone"
            data["inverter_control_last_result"] = "OFF"
            data["inverter_control_last_run"] = dt_util.now().strftime("%Y-%m-%d %H:%M:%S")
            if mode == HUAWEI_AC_CHARGE:
                data["huawei_ac_status"] = "WSTRZYMANE"
                data["huawei_ac_reason"] = "Sterowanie falownikiem jest wyłączone"
            return data

        desired: list[tuple[str, str, Any]] = []
        action = ""
        executor_mode = mode

        def sw(entity_id: str, value: bool) -> None:
            desired.append(("switch", entity_id, bool(value)))

        def num(entity_id: str, value: float) -> None:
            desired.append(("number", entity_id, float(value)))

        def sel(entity_id: str, option: str) -> None:
            desired.append(("select", str(entity_id), str(option)))

        def _tou_charge_options(entity_id: str) -> tuple[str | None, str | None]:
            state = self.hass.states.get(entity_id)
            if state is None:
                return None, None
            options = state.attributes.get("options")
            if not isinstance(options, (list, tuple)):
                return None, None
            rejected = ("no grid", "without grid", "disable", "disabled", "off", "brak sieci")
            grid_candidates = [
                str(option)
                for option in options
                if "grid" in str(option).strip().lower()
                and not any(word in str(option).strip().lower() for word in rejected)
            ]
            no_grid_candidates = [
                str(option)
                for option in options
                if any(word in str(option).strip().lower() for word in rejected)
            ]
            grid_option = (
                min(grid_candidates, key=lambda option: (len(option), option.lower()))
                if grid_candidates
                else None
            )
            no_grid_option = (
                min(no_grid_candidates, key=lambda option: (len(option), option.lower()))
                if no_grid_candidates
                else None
            )
            return grid_option, no_grid_option

        huawei_sessions = self._huawei_ac_sessions()
        huawei_owner = bool(huawei_sessions.get(self.entry.entry_id))
        grid_switch_state = self.hass.states.get(inverter_grid_charging)
        grid_switch_readback = str(grid_switch_state.state) if grid_switch_state is not None else ""
        huawei_stage = False
        huawei_reduction = False
        if mode == HUAWEI_AC_CHARGE:
            charge_state = self.hass.states.get(inverter_max_charge_current)
            charging_state = self.hass.states.get(active_tou_charging_entity)
            grid_option, no_grid_option = _tou_charge_options(active_tou_charging_entity)
            work_options = inverter_work_mode_state.attributes.get("options", ()) if inverter_work_mode_state is not None else ()
            current_a = self._as_float(charge_state.state, None) if charge_state is not None else None
            minimum_a = self._as_float(charge_state.attributes.get("min"), None) if charge_state is not None else None
            maximum_a = self._as_float(charge_state.attributes.get("max"), None) if charge_state is not None else None
            step_a = self._as_float(charge_state.attributes.get("step"), None) if charge_state is not None else None
            target_soc = float(data["huawei_ac_target_soc"])
            soc_min = self._as_float(active_tou_soc_state.attributes.get("min", 0), None) if active_tou_soc_state is not None else None
            soc_max = self._as_float(active_tou_soc_state.attributes.get("max", 100), None) if active_tou_soc_state is not None else None
            soc_step = self._as_float(active_tou_soc_state.attributes.get("step", 1), None) if active_tou_soc_state is not None else None
            huawei_failure = "Brak gotowych encji Deye: Grid Charge, limit prądu lub kompletny aktywny program Time of Use"
            target_current_a = 0.0
            if (
                grid_switch_readback in {"on", "off"}
                and tou_active_slot is not None and charging_state is not None
                and charging_state.state in charging_state.attributes.get("options", ())
                and grid_option and no_grid_option
                and active_tou_soc is not None and math.isfinite(active_tou_soc)
                and all(v is not None and math.isfinite(v) for v in (soc_min, soc_max, soc_step))
                and soc_step > 0 and soc_min <= target_soc <= soc_max
                and math.isclose((target_soc - soc_min) / soc_step, round((target_soc - soc_min) / soc_step), abs_tol=1e-6)
                and all(v is not None and math.isfinite(v) for v in (current_a, minimum_a, maximum_a, step_a))
                and 0 <= minimum_a < maximum_a and step_a > 0
                and inverter_work_mode_pv_charge_option.lower() in [str(opt).lower() for opt in work_options]
                and (not tou_use_timer_switch or data["inverter_tou_use_timer_state"] in {"on", "off"})
                and not (full_soc_charge_lock or battery_voltage_high_lock or battery_voltage_low_lock)
            ):
                target_current_a = huawei_charge_current_a(
                    data["huawei_ac_budget_w"], data["huawei_ac_voltage_v"],
                    min(maximum_a, data["huawei_ac_current_cap_a"]),
                    minimum_a=minimum_a, step_a=step_a,
                )
                huawei_failure = "Nadwyżka jest mniejsza niż najniższy obsługiwany prąd Deye"
            if target_current_a <= 0.0:
                mode = data["huawei_ac_fallback_mode"]
                data["mode"] = mode
                data["reason"] = data["huawei_ac_fallback_reason"]
                data["huawei_ac_status"] = "WSTRZYMANE"
                data["huawei_ac_reason"] = huawei_failure
                executor_mode = mode
            else:
                data["huawei_ac_target_current_a"] = target_current_a
                other_settings_confirmed = (
                    inverter_work_mode_current.lower() == inverter_work_mode_pv_charge_option.lower()
                    and charging_state.state == grid_option
                    and active_tou_soc == target_soc
                    and (not tou_use_timer_switch or data["inverter_tou_use_timer_state"] == "on")
                )
                already_armed = huawei_owner and grid_switch_readback == "on"
                huawei_reduction = already_armed and target_current_a < current_a
                huawei_stage = not other_settings_confirmed or (
                    not already_armed and not math.isclose(current_a, target_current_a, abs_tol=1e-6)
                )
                if dry_run:
                    data["huawei_ac_status"] = "DRY-RUN"
                elif huawei_stage:
                    data["huawei_ac_status"] = "UZBRAJANIE — OCZEKUJĘ NA NASTAWY DEYE"
                elif grid_switch_readback == "on":
                    data["huawei_ac_status"] = "AKTYWNE"
                else:
                    data["huawei_ac_status"] = "OCZEKUJĘ NA WŁĄCZENIE DEYE"

        def add_tou_commands(*, grid_charge: bool, target_soc: float, reason: str) -> None:
            """Synchronize the active Deye TOU slot with every HomeOn decision."""
            slot = tou_active_slot
            data["inverter_tou_active_slot"] = slot or 0
            data["inverter_tou_control_status"] = "BRAK ENCJI TIME OF USE"
            if slot is None:
                return
            entities = tou_slots[slot]
            charging_entity = entities["charging"]
            soc_entity = entities["soc"]
            grid_option, no_grid_option = _tou_charge_options(charging_entity)
            option = grid_option if grid_charge else no_grid_option
            data["inverter_tou_charging_entity"] = charging_entity
            data["inverter_tou_soc_entity"] = soc_entity
            data["inverter_tou_grid_option"] = grid_option or "NIE ROZPOZNANO"
            data["inverter_tou_no_grid_option"] = no_grid_option or "NIE ROZPOZNANO"
            data["inverter_tou_requested_mode"] = "GRID CHARGE" if grid_charge else "BEZ ŁADOWANIA Z SIECI"
            data["inverter_tou_reason"] = reason
            target_soc = min(100.0, max(0.0, float(target_soc)))
            if grid_charge:
                target_soc = max(current_soc, target_soc)
            data["inverter_tou_target_soc"] = round(target_soc, 0)
            if option is not None:
                sel(charging_entity, option)
            if self.hass.states.get(soc_entity) is not None:
                num(soc_entity, target_soc)
            if option is not None and self.hass.states.get(soc_entity) is not None:
                data["inverter_tou_control_status"] = (
                    "AKTYWNE — GRID CHARGE I CEL SOC"
                    if grid_charge
                    else "AKTYWNE — PRZYWRÓCONO TRYB I CEL ROZŁADOWANIA"
                )
            elif option is not None:
                data["inverter_tou_control_status"] = "CZĘŚCIOWE — USTAWIONO TRYB BEZ ENCJI SOC"
            else:
                data["inverter_tou_control_status"] = "BŁĄD — NIE ROZPOZNANO OPCJI TIME OF USE"

        # Keep the binary Solarman Use Timer enabled. The native Time of Use
        # calendar is read-only and must never receive this switch command.
        if tou_use_timer_switch:
            sw(tou_use_timer_switch, True)

        if mode == "OFF_GRID":
            executor_mode = "OFF_GRID"
            if full_soc_charge_lock:
                action = (
                    "OFF-GRID — PV zasila dom; magazyn jest pełny, więc falownik może "
                    "ograniczyć nadwyżkę, której nie można oddać do sieci"
                )
            else:
                action = (
                    "OFF-GRID — PV zasila dom, a cała dostępna nadwyżka ładuje magazyn"
                )
            data["inverter_work_mode_target"] = inverter_work_mode_pv_charge_option
            sel(inverter_work_mode_select, inverter_work_mode_pv_charge_option)
            sw(inverter_export_surplus, False)
            sw(inverter_grid_charging, False)
            num(inverter_max_charge_current, inverter_charge_current_a)
            num(inverter_max_discharge_current, inverter_discharge_current_a)

        elif mode == "SAFE_MODE":
            executor_mode = "SAFE_MODE"
            action = f"SAFE_MODE — błąd danych, ustawiam {inverter_work_mode_pv_charge_option} i blokuję handel"
            data["inverter_work_mode_target"] = inverter_work_mode_pv_charge_option
            sel(inverter_work_mode_select, inverter_work_mode_pv_charge_option)
            sw(inverter_export_surplus, False)
            sw(inverter_grid_charging, False)
            num(inverter_max_discharge_current, inverter_safe_discharge_current_a)

        elif mode == "HOME_BATTERY_PRIORITY":
            action = f"Ochrona domu — przywracam {inverter_work_mode_pv_charge_option} i pełną moc rozładowania dla autokonsumpcji"
            data["inverter_work_mode_target"] = inverter_work_mode_pv_charge_option
            sel(inverter_work_mode_select, inverter_work_mode_pv_charge_option)
            sw(inverter_grid_charging, False)
            sw(inverter_export_surplus, sell_solar_allowed)
            num(inverter_max_discharge_current, inverter_discharge_current_a)

        elif (
            full_soc_charge_lock
            and sell_solar_allowed
            and pv_export_surplus_w > 50.0
            and mode not in (
                "SELL_BATTERY_HIGH_PRICE",
                "PREPARE_NEGATIVE_PRICE_WINDOW",
                "MONTHLY_FULL_CHARGE",
                "MONTHLY_FULL_CHARGE_PV",
                "BATTERY_VOLTAGE_HIGH",
            )
        ):
            executor_mode = "FULL_BATTERY_PV_EXPORT"
            action = "Magazyn pełny i cena dodatnia — Export First sprzedaje wyłącznie bieżącą nadwyżkę PV"
            data["inverter_work_mode_target"] = inverter_work_mode_sell_option
            sel(inverter_work_mode_select, inverter_work_mode_sell_option)
            sw(inverter_export_surplus, True)
            sw(inverter_grid_charging, False)
            num(inverter_max_charge_current, 0.0)
            num(inverter_max_discharge_current, 0.0)

        elif weather_lock:
            executor_mode = "WEATHER_HOLD_RESERVE"
            action = f"Pogoda/PV: ustawiam {inverter_work_mode_pv_charge_option} i zostawiam energię na kolejny dzień"
            data["inverter_work_mode_target"] = inverter_work_mode_pv_charge_option
            sel(inverter_work_mode_select, inverter_work_mode_pv_charge_option)
            sw(inverter_export_surplus, sell_solar_allowed)
            sw(inverter_grid_charging, False)
            num(inverter_max_discharge_current, inverter_discharge_current_a)

        elif mode == "BATTERY_VOLTAGE_HIGH":
            action = "Wysokie napięcie baterii — zatrzymuję każde ładowanie i pozwalam zasilać dom"
            data["inverter_work_mode_target"] = inverter_work_mode_pv_charge_option
            sel(inverter_work_mode_select, inverter_work_mode_pv_charge_option)
            sw(inverter_grid_charging, False)
            sw(inverter_export_surplus, sell_solar_allowed)
            num(inverter_max_charge_current, 0.0)
            num(inverter_max_discharge_current, inverter_discharge_current_a)

        elif mode == "BATTERY_VOLTAGE_LOW":
            action = "Niskie napięcie baterii — blokuję rozładowanie i odbudowuję napięcie z sieci"
            data["inverter_work_mode_target"] = inverter_work_mode_pv_charge_option
            sel(inverter_work_mode_select, inverter_work_mode_pv_charge_option)
            sw(inverter_export_surplus, False)
            sw(inverter_grid_charging, True)
            num(inverter_max_charge_current, inverter_charge_current_a)
            num(inverter_max_discharge_current, 0.0)

        elif mode == "EMERGENCY_RESERVE":
            action = f"Awaryjny SOC — ustawiam {inverter_work_mode_pv_charge_option}, włączam ładowanie z sieci i blokuję eksport"
            data["inverter_work_mode_target"] = inverter_work_mode_pv_charge_option
            sel(inverter_work_mode_select, inverter_work_mode_pv_charge_option)
            sw(inverter_export_surplus, False)
            sw(inverter_grid_charging, True)
            num(inverter_max_charge_current, inverter_charge_current_a)
            num(inverter_max_discharge_current, inverter_discharge_current_a)

        elif mode == "MONTHLY_FULL_CHARGE":
            action = "Miesięczny cykl — ustawiam cel 100%, ładuję z sieci w najtańszym oknie i blokuję eksport"
            data["inverter_work_mode_target"] = inverter_work_mode_pv_charge_option
            sel(inverter_work_mode_select, inverter_work_mode_pv_charge_option)
            sw(inverter_export_surplus, False)
            sw(inverter_grid_charging, True)
            num(inverter_max_charge_current, inverter_charge_current_a)
            num(inverter_max_discharge_current, inverter_discharge_current_a)

        elif mode == "MONTHLY_FULL_CHARGE_PV":
            action = "Miesięczny cykl — ustawiam cel 100% i ładuję magazyn z nadwyżki PV bez zakupu z sieci"
            data["inverter_work_mode_target"] = inverter_work_mode_pv_charge_option
            sel(inverter_work_mode_select, inverter_work_mode_pv_charge_option)
            sw(inverter_export_surplus, False)
            sw(inverter_grid_charging, False)
            num(inverter_max_charge_current, inverter_charge_current_a)
            num(inverter_max_discharge_current, inverter_discharge_current_a)

        elif mode == "PREPARE_NEGATIVE_PRICE_WINDOW":
            neg_energy_to_free_kwh = self._as_float(data.get("negative_price_energy_to_free_kwh"), 0.0) or 0.0
            neg_export_w = self._as_float(data.get("negative_price_prepare_export_w"), inverter_export_target_w) or inverter_export_target_w
            neg_export_w = min(inverter_export_target_w, max(500.0, float(neg_export_w)))
            action = "Przygotowanie przed ceną ujemną — zwalniam %.2f kWh w magazynie, limit eksportu %.0f W" % (neg_energy_to_free_kwh, neg_export_w)
            data["inverter_work_mode_target"] = inverter_work_mode_sell_option
            sel(inverter_work_mode_select, inverter_work_mode_sell_option)
            sw(inverter_grid_charging, False)
            num(inverter_max_discharge_current, inverter_discharge_current_a)
            sw(inverter_export_surplus, True)

        elif mode == "NEGATIVE_PRICE_EXPORT_BLOCK":
            executor_mode = "NEGATIVE_PRICE_EXPORT_BLOCK"
            action = f"Cena sprzedaży ujemna — ustawiam {inverter_work_mode_pv_charge_option} i blokuję eksport z baterii"
            data["inverter_work_mode_target"] = inverter_work_mode_pv_charge_option
            sel(inverter_work_mode_select, inverter_work_mode_pv_charge_option)
            sw(inverter_export_surplus, False)
            sw(inverter_grid_charging, False)
            num(inverter_max_discharge_current, inverter_discharge_current_a)

        elif mode in ("NEGATIVE_IMPORT", "CHEAP_CHARGE", "PROFIT_RECHARGE"):
            action = (
                f"Odtwarzanie energii sprzedanej drogo — ustawiam {inverter_work_mode_pv_charge_option}, "
                "ładuję z sieci tylko w wybranym tanim oknie i blokuję eksport"
                if mode == "PROFIT_RECHARGE"
                else f"Tania energia — ustawiam {inverter_work_mode_pv_charge_option}, ładuję z sieci i blokuję eksport"
            )
            data["inverter_work_mode_target"] = inverter_work_mode_pv_charge_option
            sel(inverter_work_mode_select, inverter_work_mode_pv_charge_option)
            sw(inverter_export_surplus, False)
            sw(inverter_grid_charging, True)
            num(inverter_max_charge_current, inverter_charge_current_a)
            num(inverter_max_discharge_current, inverter_discharge_current_a)

        elif mode == "PV_LOW_PRICE_CHARGE":
            action = f"Najgorsza godzina sprzedaży — {inverter_work_mode_pv_charge_option}; Deye ładuje magazyn z PV i sprzedaje pozostałą nadwyżkę"
            data["inverter_work_mode_target"] = inverter_work_mode_pv_charge_option
            sel(inverter_work_mode_select, inverter_work_mode_pv_charge_option)
            sw(inverter_grid_charging, False)
            sw(inverter_export_surplus, sell_solar_allowed)
            num(inverter_max_charge_current, inverter_charge_current_a)
            num(inverter_max_discharge_current, inverter_discharge_current_a)

        elif mode == "PV_PRICE_EXPORT":
            if full_soc_charge_lock:
                action = f"Magazyn pełny — {inverter_work_mode_pv_charge_option} sprzedaje bieżącą nadwyżkę PV bez rozładowywania baterii"
                data["inverter_work_mode_target"] = inverter_work_mode_pv_charge_option
                sel(inverter_work_mode_select, inverter_work_mode_pv_charge_option)
                sw(inverter_grid_charging, False)
                num(inverter_max_charge_current, 0.0)
                num(inverter_max_discharge_current, 0.0)
                sw(inverter_export_surplus, sell_solar_allowed)
            else:
                action = f"Poza najgorszymi godzinami — zatrzymuję ładowanie baterii i {inverter_work_mode_pv_charge_option} sprzedaje nadwyżkę PV"
                data["inverter_work_mode_target"] = inverter_work_mode_pv_charge_option
                sel(inverter_work_mode_select, inverter_work_mode_pv_charge_option)
                sw(inverter_grid_charging, False)
                num(inverter_max_charge_current, 0.0)
                num(inverter_max_discharge_current, inverter_discharge_current_a)
                sw(inverter_export_surplus, sell_solar_allowed)

        elif (
            mode == "SELL_BATTERY_HIGH_PRICE"
            and safe_export_limit_w > 0
            and (plan_safe_to_sell_kwh > 0.3 or pv_export_opportunity)
        ):
            if plan_safe_to_sell_kwh > 0.3:
                action = "Sprzedaż bezpiecznej nadwyżki baterii %.2f kWh i bieżącej nadwyżki PV, limit eksportu %.0f W" % (
                    plan_safe_to_sell_kwh,
                    safe_export_limit_w,
                )
                discharge_current = inverter_discharge_current_a
            else:
                action = "Sprzedaż bieżącej nadwyżki PV %.0f W bez wymuszania rozładowania baterii" % safe_export_limit_w
                discharge_current = inverter_discharge_current_a
            work_mode = (
                inverter_work_mode_sell_option
                if plan_safe_to_sell_kwh > 0.3
                else inverter_work_mode_pv_charge_option
            )
            data["inverter_work_mode_target"] = work_mode
            sel(inverter_work_mode_select, work_mode)
            sw(inverter_grid_charging, False)
            num(inverter_max_discharge_current, discharge_current)
            sw(inverter_export_surplus, True)

        elif mode == "SELL_BATTERY_HIGH_PRICE":
            executor_mode = "DISCHARGE_TARGET_HOLD"
            action = f"Cel sprzedaży baterii osiągnięty — {inverter_work_mode_pv_charge_option}; kończę rozładowanie, ale Sell Solar nadal przepuszcza nadwyżkę PV"
            data["inverter_work_mode_target"] = inverter_work_mode_pv_charge_option
            sel(inverter_work_mode_select, inverter_work_mode_pv_charge_option)
            sw(inverter_export_surplus, sell_solar_allowed)
            sw(inverter_grid_charging, False)
            num(inverter_max_discharge_current, inverter_discharge_current_a)

        elif mode == "PV_REALITY_HOLD":
            action = f"Realna produkcja PV jest słaba — {inverter_work_mode_pv_charge_option} chroni magazyn, a dodatnia cena pozwala sprzedać nadwyżkę PV"
            data["inverter_work_mode_target"] = inverter_work_mode_pv_charge_option
            sel(inverter_work_mode_select, inverter_work_mode_pv_charge_option)
            sw(inverter_grid_charging, False)
            sw(inverter_export_surplus, sell_solar_allowed)
            num(inverter_max_discharge_current, inverter_discharge_current_a)

        elif mode == "WAIT_BETTER_SELL_PRICE":
            data["inverter_work_mode_target"] = inverter_work_mode_pv_charge_option
            sel(inverter_work_mode_select, inverter_work_mode_pv_charge_option)
            sw(inverter_grid_charging, False)
            num(inverter_max_discharge_current, inverter_discharge_current_a)
            if full_soc_charge_lock:
                action = "Magazyn pełny — sprzedaję tylko nadwyżkę PV, a bateria może zasilać dom"
                sw(inverter_export_surplus, sell_solar_allowed)
            else:
                action = "Czekam na lepszą cenę — bateria zasila dom, ale nie jest sprzedawana do sieci"
                sw(inverter_export_surplus, False)
                num(inverter_max_charge_current, inverter_charge_current_a)

        elif mode == HUAWEI_AC_CHARGE:
            action = data["huawei_ac_reason"]
            data["inverter_work_mode_target"] = inverter_work_mode_pv_charge_option
            sel(inverter_work_mode_select, inverter_work_mode_pv_charge_option)
            sw(inverter_grid_charging, not huawei_stage)
            sw(inverter_export_surplus, sell_solar_allowed)
            num(inverter_max_charge_current, data["huawei_ac_target_current_a"])

        elif mode == "PV_CHARGE":
            action = f"Ładowanie z PV — {inverter_work_mode_pv_charge_option}; Deye ładuje magazyn i sprzedaje nadwyżkę przy dodatniej cenie"
            data["inverter_work_mode_target"] = inverter_work_mode_pv_charge_option
            sel(inverter_work_mode_select, inverter_work_mode_pv_charge_option)
            sw(inverter_grid_charging, False)
            sw(inverter_export_surplus, sell_solar_allowed)
            num(inverter_max_charge_current, inverter_charge_current_a)
            num(inverter_max_discharge_current, inverter_discharge_current_a)

        elif mode == "EXPENSIVE_SELF_USE":
            action = f"Droga energia — {inverter_work_mode_pv_charge_option}; Deye zasila dom i sprzedaje tylko nadwyżkę PV"
            data["inverter_work_mode_target"] = inverter_work_mode_pv_charge_option
            sel(inverter_work_mode_select, inverter_work_mode_pv_charge_option)
            sw(inverter_grid_charging, False)
            sw(inverter_export_surplus, sell_solar_allowed)
            num(inverter_max_discharge_current, inverter_discharge_current_a)

        elif mode == "MORNING_RESERVE_HOLD":
            action = "Rezerwa do rana osiągnięta — Time of Use chroni wymagany SOC, a bateria nadal może zasilać dom"
            data["inverter_work_mode_target"] = inverter_work_mode_pv_charge_option
            sel(inverter_work_mode_select, inverter_work_mode_pv_charge_option)
            sw(inverter_grid_charging, False)
            sw(inverter_export_surplus, sell_solar_allowed)
            num(inverter_max_discharge_current, inverter_discharge_current_a)

        else:
            executor_mode = "NORMAL_SAFE"
            if night_self_use_active and current_soc > minimum_soc + 1.0:
                action = (
                    f"Nocna autokonsumpcja — {inverter_work_mode_pv_charge_option}; bateria pokrywa odbiory domu "
                    f"do minimalnego SOC {minimum_soc:.0f}%"
                )
                discharge_current = inverter_discharge_current_a
            else:
                action = f"Normalna praca — {inverter_work_mode_pv_charge_option}; Deye sam zarządza domem, magazynem i nadwyżką PV"
                discharge_current = inverter_discharge_current_a
            data["inverter_work_mode_target"] = inverter_work_mode_pv_charge_option
            sel(inverter_work_mode_select, inverter_work_mode_pv_charge_option)
            sw(inverter_grid_charging, False)
            sw(inverter_export_surplus, sell_solar_allowed)
            num(inverter_max_charge_current, inverter_charge_current_a)
            num(inverter_max_discharge_current, discharge_current)

        tou_grid_charge = (
            not battery_voltage_high_lock
            and (
                (
                    executor_mode in {
                        "CHEAP_CHARGE",
                        "PROFIT_RECHARGE",
                        "NEGATIVE_IMPORT",
                        "EMERGENCY_RESERVE",
                        HUAWEI_AC_CHARGE,
                    }
                    and not full_soc_charge_lock
                )
                or executor_mode == "MONTHLY_FULL_CHARGE"
                or executor_mode == "BATTERY_VOLTAGE_LOW"
            )
        )
        if tou_grid_charge:
            if executor_mode == HUAWEI_AC_CHARGE:
                tou_target_soc = data["huawei_ac_target_soc"]
                tou_reason = "Ładowanie AC Huawei — prąd ograniczony dostępną nadwyżką"
            elif executor_mode == "MONTHLY_FULL_CHARGE":
                tou_target_soc = 100.0
                tou_reason = "miesięczne ładowanie magazynu do 100%"
            elif executor_mode == "BATTERY_VOLTAGE_LOW":
                tou_target_soc = float(
                    self._as_float(
                        data.get("battery_voltage_recovery_target_soc"),
                        min(100.0, current_soc + 10.0),
                    )
                    or min(100.0, current_soc + 10.0)
                )
                tou_reason = "odbudowa napięcia baterii po progu niskiego napięcia"
            else:
                target_key = (
                    "profit_recharge_grid_target_soc"
                    if executor_mode == "PROFIT_RECHARGE"
                    else "cheap_charge_grid_target_soc"
                )
                tou_target_soc = float(
                    self._as_float(
                        data.get(target_key),
                        data.get("charge_target_soc", 95.0),
                    )
                    or 95.0
                )
                tou_reason = (
                    "odtworzenie energii sprzedanej drogo w najtańszym oknie"
                    if executor_mode == "PROFIT_RECHARGE"
                    else "ładowanie z sieci"
                )
        elif executor_mode == "MORNING_RESERVE_HOLD":
            tou_target_soc = float(self._as_float(data.get("self_use_reserve_soc"), minimum_soc) or minimum_soc)
            tou_reason = "ochrona rezerwy do rana"
        elif executor_mode in {
            "DISCHARGE_TARGET_HOLD",
            "NEGATIVE_PRICE_EXPORT_BLOCK",
        }:
            tou_target_soc = float(self._as_float(data.get("discharge_target_soc"), minimum_soc) or minimum_soc)
            tou_reason = "świadome zatrzymanie rozładowania na rezerwie"
        elif executor_mode in {"WEATHER_HOLD_RESERVE", "PV_REALITY_HOLD"}:
            # Weak PV blocks deliberate battery export, not household
            # self-consumption. Zero Export To CT prevents sale from the
            # battery while the minimum TOU SOC lets it cover the home load.
            tou_target_soc = minimum_soc
            tou_reason = "słabe PV — blokada handlu, autokonsumpcja do minimalnego SOC"
        elif executor_mode == "OFF_GRID":
            tou_target_soc = minimum_soc
            tou_reason = "OFF-GRID — PV i magazyn zasilają dom bez ładowania z sieci"
        elif executor_mode == "MONTHLY_FULL_CHARGE_PV":
            tou_target_soc = 100.0
            tou_reason = "miesięczne ładowanie z PV do 100% bez zakupu z sieci"
        elif executor_mode in {"PV_LOW_PRICE_CHARGE", "PV_CHARGE"}:
            # The Deye TOU SOC is also the discharge floor. Setting the PV
            # charge target here (often 95%) made the inverter import from the
            # grid instead of using an available battery. PV surplus charges
            # naturally in Zero Export mode, so keep the discharge floor at the
            # configured inverter minimum whenever grid charging is disabled.
            tou_target_soc = minimum_soc
            tou_reason = "ładowanie z PV bez blokowania rozładowania baterii"
        else:
            # TOU must not stop Deye at a higher dynamic reserve while HomeOn
            # is actively requesting discharge. HomeOn changes to HOLD itself.
            tou_target_soc = minimum_soc
            tou_reason = "rozładowanie do minimalnego SOC falownika"
        add_tou_commands(grid_charge=tou_grid_charge, target_soc=tou_target_soc, reason=tou_reason)

        # While turning AC off, do not restore a bigger shared current until
        # the grid permission has been read back as off. The check also covers
        # restart during AC charging when the opt-in is still set.
        huawei_wants_stop = not tou_grid_charge and (
            huawei_owner or (data.get("huawei_ac_enabled") and grid_switch_readback == "on")
        )
        huawei_stop_pending = huawei_wants_stop and grid_switch_readback != "off"
        if huawei_stop_pending:
            sw(inverter_grid_charging, False)
            if not battery_voltage_high_lock and not full_soc_charge_lock:
                desired = [cmd for cmd in desired if cmd[1] != inverter_max_charge_current or cmd[2] <= 0.0]
                # If Deye will not confirm the permission switch, 0 A is a
                # second way to stop the charge whenever the register accepts it.
                if huawei_owner and grid_switch_readback not in {"on", "off"}:
                    num(inverter_max_charge_current, 0.0)
        elif huawei_owner and not tou_grid_charge and executor_mode in {"EXPENSIVE_SELF_USE", "PV_REALITY_HOLD"}:
            num(inverter_max_charge_current, inverter_charge_current_a)

        # Deye accepts only a limited number of changes in one control cycle.
        # Put the commands which actually enable charging or household
        # self-use first. Previously the active TOU SOC was normally seventh,
        # so after a slot change the inverter could keep the old high SOC and
        # import expensive energy even though the battery was available.
        def _command_priority(command: tuple[str, str, Any]) -> int:
            domain, entity_id, _value = command
            is_tou_charge = (
                domain == "select"
                and entity_id == active_tou_charging_entity
            )
            is_tou_soc = (
                domain == "number"
                and entity_id == active_tou_soc_entity
            )

            if huawei_stop_pending and entity_id == inverter_grid_charging:
                return -5
            if executor_mode == HUAWEI_AC_CHARGE:
                if entity_id == inverter_grid_charging:
                    return -5 if huawei_stage else 10
                if entity_id == inverter_max_charge_current:
                    return -4
            if entity_id in {inverter_work_mode_select, tou_use_timer_switch}:
                return 0
            if executor_mode == "OFF_GRID":
                # On a real outage, disabling grid-dependent functions and
                # restoring PV/battery current limits is more urgent than the
                # auxiliary TOU SOC write.
                if entity_id == inverter_grid_charging:
                    return 1
                if entity_id == inverter_export_surplus:
                    return 2
                if entity_id == inverter_max_charge_current:
                    return 3
                if entity_id == inverter_max_discharge_current:
                    return 4
                if is_tou_charge:
                    return 5
                if is_tou_soc:
                    return 6
            if executor_mode == "PV_PRICE_EXPORT":
                # Exporting the current PV surplus needs four settings to be
                # applied together.  In particular, Sell Solar must not be
                # deferred behind TOU housekeeping and the battery charging
                # current must be zero until the selected cheap PV hour.
                if entity_id == inverter_grid_charging:
                    return 1
                if entity_id == inverter_export_surplus:
                    return 2
                if entity_id == inverter_max_charge_current:
                    return 3
                if entity_id == inverter_max_discharge_current:
                    return 4
                if is_tou_charge:
                    return 5
                if is_tou_soc:
                    return 6
            if tou_grid_charge:
                if entity_id == inverter_grid_charging:
                    return 1
                if is_tou_charge:
                    return 2
                if is_tou_soc:
                    return 3
                if entity_id == inverter_max_charge_current:
                    return 4
                if entity_id == inverter_max_discharge_current:
                    return 5
            else:
                if entity_id == inverter_max_discharge_current:
                    return 1
                if is_tou_charge:
                    return 2
                if is_tou_soc:
                    return 3
                if entity_id == inverter_grid_charging:
                    return 4
                if entity_id == inverter_max_charge_current:
                    return 5
            return 10

        if full_soc_charge_lock:
            if not monthly_full_charge_mode and not battery_voltage_low_mode:
                desired = [
                    command
                    for command in desired
                    if not (
                        (command[0] == "number" and command[1] == inverter_max_charge_current)
                        or (command[0] == "switch" and command[1] == inverter_grid_charging)
                    )
                ]
                num(inverter_max_charge_current, 0.0)
                sw(inverter_grid_charging, False)
                action = f"{action}; ochrona pełnego SOC: prąd ładowania 0 A"

        if battery_voltage_high_lock:
            desired = [
                command
                for command in desired
                if not (
                    (command[0] == "number" and command[1] == inverter_max_charge_current)
                    or (command[0] == "switch" and command[1] == inverter_grid_charging)
                )
            ]
            num(inverter_max_charge_current, 0.0)
            sw(inverter_grid_charging, False)
            action = f"{action}; ochrona wysokiego napięcia: ładowanie 0 A"
        elif battery_voltage_low_lock and executor_mode == "OFF_GRID":
            num(inverter_max_discharge_current, inverter_safe_discharge_current_a)
            action = f"{action}; niskie napięcie baterii: ograniczam rozładowanie w OFF-GRID"

        data["inverter_control_executor_mode"] = executor_mode
        data["inverter_control_action"] = action

        # A safety override can replace a value prepared by the strategy.
        # Send only the final value for each entity.
        deduplicated: dict[tuple[str, str], tuple[str, str, Any]] = {}
        for command in desired:
            deduplicated[(command[0], command[1])] = command
        desired = sorted(deduplicated.values(), key=_command_priority)

        preview = []
        change_preview = []
        changed_preview = []
        unchanged_preview = []
        service_preview = []
        current_preview = []

        def _short(text: str, limit: int = 240) -> str:
            text = str(text or "")
            return text if len(text) <= limit else text[: limit - 3] + "..."

        def _current_state(entity_id: str) -> str:
            state = self.hass.states.get(entity_id)
            if state is None:
                return "BRAK_ENCJI"
            return str(state.state)

        def _target_state(domain: str, value: Any) -> str:
            if domain == "switch":
                return "on" if bool(value) else "off"
            if domain == "select":
                return str(value)
            try:
                return "%g" % float(value)
            except Exception:
                return str(value)

        def _display_target(domain: str, value: Any) -> str:
            if domain == "switch":
                return "ON" if bool(value) else "OFF"
            if domain == "select":
                return str(value)
            try:
                return "%g" % float(value)
            except Exception:
                return str(value)

        def _same_state(domain: str, current: str, value: Any, entity_id: str) -> bool:
            if current == "BRAK_ENCJI":
                return False
            if domain == "switch":
                wanted = bool(value)
                if entity_id == inverter_grid_charging and (huawei_stop_pending or executor_mode == HUAWEI_AC_CHARGE):
                    return str(current).lower() == ("on" if wanted else "off")
                current_bool = str(current).lower() in ("on", "true", "1")
                return current_bool == wanted
            if domain == "select":
                return str(current).strip().lower() == str(value).strip().lower()
            if domain == "number":
                try:
                    tolerance = 1e-6 if executor_mode == HUAWEI_AC_CHARGE else 0.05
                    return abs(float(str(current).replace(",", ".")) - float(value)) <= tolerance
                except Exception:
                    return False
            return False

        changed_commands: list[tuple[str, str, Any]] = []
        for domain, entity_id, value in desired:
            current = _current_state(entity_id)
            target = _target_state(domain, value)
            target_display = _display_target(domain, value)
            same = _same_state(domain, current, value, entity_id)

            preview.append(entity_id + ": " + target_display)
            current_preview.append(entity_id + "=" + current)

            flag = "BEZ ZMIAN" if same else "ZMIANA"
            line = entity_id + ": " + current + " -> " + target + " (" + flag + ")"
            change_preview.append(line)

            if same:
                unchanged_preview.append(line)
            else:
                changed_preview.append(line)
                changed_commands.append((domain, entity_id, value))

            if domain == "switch":
                service = "switch." + ("turn_on" if bool(value) else "turn_off") + " entity_id=" + entity_id
            elif domain == "number":
                service = "number.set_value entity_id=" + entity_id + " value=" + target
            elif domain == "select":
                service = "select.select_option entity_id=" + entity_id + " option=" + target
            else:
                service = domain + " " + entity_id + " " + target

            if not same:
                service_preview.append(service)

        data["inverter_deye_command_count"] = len(desired)
        data["inverter_deye_changed_count"] = len(changed_preview)
        data["inverter_deye_unchanged_count"] = len(unchanged_preview)

        # HOMEON_DEYE_SAFE_DRIVER_START
        deye_min_command_interval_seconds = max(
            0.0,
            self._runtime_float("deye_min_command_interval_seconds", 120.0),
        )
        deye_max_changes_per_run = max(
            1.0,
            self._runtime_float("deye_max_changes_per_run", 6.0),
        )
        deye_driver_changed_count_runtime = len(changed_preview)
        deye_driver_last_control_hash = "|".join(preview)

        data["deye_driver_safety_status"] = "DRY_RUN" if dry_run else "READY"
        data["deye_driver_block_reason"] = "Brak blokady"
        data["deye_driver_min_interval_seconds"] = round(deye_min_command_interval_seconds, 0)
        data["deye_driver_max_changes_per_run"] = round(deye_max_changes_per_run, 0)
        data["deye_driver_changed_count_runtime"] = deye_driver_changed_count_runtime
        data["deye_driver_last_control_hash"] = _short(deye_driver_last_control_hash)
        last_sent_hash = str(getattr(self, "_homeon_last_control_hash", "") or "")
        last_sent_ts = float(getattr(self, "_homeon_last_control_ts", 0.0) or 0.0)
        confirmation_age = max(0.0, dt_util.now().timestamp() - last_sent_ts) if last_sent_ts else 0.0

        if not changed_preview:
            data["deye_command_confirmation"] = "CONFIRMED"
            data["deye_command_confirmation_reason"] = "Deye ma wszystkie wymagane nastawy"
        elif last_sent_hash == deye_driver_last_control_hash and confirmation_age > 180.0:
            data["deye_command_confirmation"] = "NOT_APPLIED"
            data["deye_command_confirmation_reason"] = (
                f"Po {confirmation_age:.0f} s Deye nadal nie potwierdził {len(changed_preview)} zmian"
            )[:240]
        elif last_sent_hash == deye_driver_last_control_hash:
            data["deye_command_confirmation"] = "PENDING"
            data["deye_command_confirmation_reason"] = (
                f"Oczekuję na potwierdzenie {len(changed_preview)} zmian przez Deye"
            )[:240]
        else:
            data["deye_command_confirmation"] = "NEW_PLAN"
            data["deye_command_confirmation_reason"] = f"Nowy plan zawiera {len(changed_preview)} zmian"
        # HOMEON_DEYE_SAFE_DRIVER_END

        data["inverter_deye_plan"] = _short(" | ".join(preview))
        data["inverter_deye_current_states"] = _short(" | ".join(current_preview))
        data["inverter_deye_changes"] = _short(" | ".join(change_preview))
        data["inverter_deye_changed_only"] = _short(
            " | ".join(changed_preview)
            if changed_preview
            else "Brak realnych zmian - Deye ma już takie nastawy"
        )
        data["inverter_deye_services"] = _short(" | ".join(service_preview))

        if dry_run:
            data["inverter_deye_test_mode"] = "DRY-RUN — tylko pokazuję, nic nie zapisuję do Deye"
        else:
            data["inverter_deye_test_mode"] = "REAL — komendy mogą być zapisane do Deye"
        if dry_run:
            data["inverter_control_last_result"] = "DRY-RUN: " + str(data.get("inverter_deye_changes", " | ".join(preview)))
            data["inverter_control_last_run"] = dt_util.now().strftime("%Y-%m-%d %H:%M:%S")
            return data

        if executor_mode == HUAWEI_AC_CHARGE and not huawei_stage:
            huawei_sessions[self.entry.entry_id] = True
        elif executor_mode != HUAWEI_AC_CHARGE and (tou_grid_charge or grid_switch_readback == "off"):
            huawei_sessions.pop(self.entry.entry_id, None)

        if not changed_commands:
            data["inverter_control_last_result"] = "Bez zmian — Deye ma już wszystkie wymagane nastawy"
            data["inverter_control_last_run"] = dt_util.now().strftime("%Y-%m-%d %H:%M:%S")
            return data

        control_hash = "|".join(preview)
        now_ts = dt_util.now().timestamp()
        last_hash = getattr(self, "_homeon_last_control_hash", None)
        last_ts = getattr(self, "_homeon_last_control_ts", 0.0)

        elapsed_since_last_send = now_ts - float(last_ts or 0.0)
        last_executor_mode = str(getattr(self, "_homeon_last_executor_mode", ""))
        if (
            last_ts
            and elapsed_since_last_send < deye_min_command_interval_seconds
            and (control_hash == last_hash or last_executor_mode == executor_mode)
            and not (huawei_stop_pending or huawei_reduction or (executor_mode == HUAWEI_AC_CHARGE and huawei_stage and grid_switch_readback == "on"))
        ):
            data["deye_driver_safety_status"] = "WAITING_MIN_INTERVAL"
            data["deye_driver_block_reason"] = (
                f"Czekam na minimalny odstęp komend Deye: "
                f"{deye_min_command_interval_seconds:.0f} s"
            )
            data["inverter_control_last_result"] = (
                f"Bez wysyłania — od ostatniej komendy minęło "
                f"{elapsed_since_last_send:.0f} z {deye_min_command_interval_seconds:.0f} s"
            )
            data["inverter_control_last_run"] = dt_util.now().strftime("%Y-%m-%d %H:%M:%S")
            return data


        # HOMEON_DEYE_SAFE_DRIVER_EXEC_START
        max_changes = int(deye_max_changes_per_run)
        commands_to_send = changed_commands[:max_changes]
        deferred_commands = changed_commands[max_changes:]
        if deferred_commands:
            data["deye_driver_safety_status"] = "PARTIAL_CHANGE_LIMIT"
            data["deye_driver_block_reason"] = (
                f"Wykonuję {len(commands_to_send)} z {len(changed_commands)} zmian; "
                f"pozostałe {len(deferred_commands)} przechodzą do kolejnego cyklu."
            )[:240]
            data["inverter_deye_test_mode"] = "REAL — część zmian odłożona do kolejnego cyklu"
        # HOMEON_DEYE_SAFE_DRIVER_EXEC_END
        actions: list[str] = []

        for domain, entity_id, value in commands_to_send:
            if domain == "switch":
                await self._async_set_switch(entity_id, bool(value), actions)
                if (
                    entity_id == inverter_grid_charging and not value
                    and (huawei_stop_pending or executor_mode == HUAWEI_AC_CHARGE)
                    and any(error in actions[-1] for error in ("BŁĄD", "brak encji"))
                ):
                    current_state = self.hass.states.get(inverter_max_charge_current)
                    current_minimum = self._as_float(current_state.attributes.get("min"), None) if current_state is not None else None
                    if current_minimum == 0.0:
                        await self._async_set_number(inverter_max_charge_current, 0.0, actions)
                    break
            elif domain == "number":
                await self._async_set_number(entity_id, float(value), actions)
                if executor_mode == HUAWEI_AC_CHARGE and entity_id == inverter_max_charge_current and any(
                    error in actions[-1] for error in ("BŁĄD", "brak encji")
                ):
                    if grid_switch_readback == "on":
                        await self._async_set_switch(inverter_grid_charging, False, actions)
                    break
            elif domain == "select":
                await self._async_set_select(entity_id, str(value), actions)

        data["inverter_control_last_result"] = " | ".join(actions) if actions else "Brak wykonanych akcji"
        data["inverter_control_last_run"] = dt_util.now().strftime("%Y-%m-%d %H:%M:%S")
        command_failed = any(
            "BŁĄD" in action or "brak encji" in action
            for action in actions
        )
        if command_failed:
            data["deye_driver_safety_status"] = "COMMAND_ERROR"
            data["deye_driver_block_reason"] = "Co najmniej jedna komenda Deye nie została wykonana"
            data["deye_command_confirmation"] = "NOT_APPLIED"
            data["deye_command_confirmation_reason"] = data["deye_driver_block_reason"]
            if executor_mode == HUAWEI_AC_CHARGE or huawei_stop_pending:
                data["huawei_ac_status"] = "BŁĄD NASTAW DEYE"
                data["huawei_ac_reason"] = "Deye nie wykonał co najmniej jednej komendy; sprawdź stan Grid Charge i prądu"
        elif deferred_commands:
            self._homeon_last_control_ts = now_ts
            self._homeon_last_executor_mode = executor_mode
            data["deye_command_confirmation"] = "PARTIAL"
            data["deye_command_confirmation_reason"] = data["deye_driver_block_reason"]
        else:
            self._homeon_last_control_hash = control_hash
            self._homeon_last_control_ts = now_ts
            self._homeon_last_executor_mode = executor_mode
            data["deye_command_confirmation"] = "SENT"
            data["deye_command_confirmation_reason"] = "Komendy wysłane — potwierdzenie zostanie sprawdzone w kolejnym cyklu"
        return data

    async def _async_apply_site_control(self, data: dict[str, Any]) -> dict[str, Any]:
        """One writer per site: use the existing Deye controller or the group."""
        if not self._conf_bool(CONF_PRO_GROUP_ENABLED, False):
            data["pro_group_status"] = "WYŁĄCZONE"
            return await self._async_apply_inverter_control(data)
        return await self._async_apply_group_export(data)

    async def _async_apply_group_export(self, data: dict[str, Any]) -> dict[str, Any]:
        """Only write Solar Sell; battery, Time of Use, work mode and caps are read-only."""
        store = self.hass.data.get(DOMAIN, {}).get(self.entry.entry_id, {})
        dry_run = bool(store.get("dry_run", True))
        control = bool(store.get("enabled", True) and store.get("inverter_control", False))
        now = dt_util.now()
        limit = self._conf_float(CONF_PRO_GROUP_LIMIT_W, 0)
        now_ts = now.timestamp()

        def option(key: str, default: str = "") -> str:
            return str(self._conf_value(key, default) or "").strip()

        first = (
            option(CONF_INVERTER_EXPORT_SURPLUS_SWITCH, INVERTER_EXPORT_SURPLUS),
            option(CONF_INVERTER_WORK_MODE_SELECT, DEFAULT_INVERTER_WORK_MODE_SELECT),
            option(CONF_GRID_CONNECTION_SENSOR),
            option(CONF_PRO_GROUP_FIRST_EXPORT_CAP),
        )
        second = (
            option(CONF_PRO_GROUP_SECOND_SOLAR_SELL),
            option(CONF_PRO_GROUP_SECOND_WORK_MODE),
            option(CONF_PRO_GROUP_SECOND_GRID),
            option(CONF_PRO_GROUP_SECOND_EXPORT_CAP),
        )
        registry = er.async_get(self.hass)

        def device_for(entity_id: str) -> str | None:
            entry = registry.async_get(entity_id) if entity_id else None
            return entry.device_id if entry is not None else None

        def member_device(mapping: tuple[str, str, str, str]) -> str | None:
            switch, mode, grid, cap = mapping
            if not (
                switch.startswith("switch.") and mode.startswith("select.")
                and grid.startswith("binary_sensor.") and cap.startswith(("number.", "sensor."))
            ):
                return None
            device = device_for(switch)
            return device if device and all(device_for(entity) == device for entity in mapping) else None

        def raw(entity_id: str, *, age: float = GROUP_READBACK_MAX_AGE_S) -> str:
            state = self._fresh_state(entity_id, age) if entity_id else None
            return str(state.state).strip() if state is not None else ""

        def make_member(mapping: tuple[str, str, str, str]) -> ExportMember:
            switch, mode, grid, cap = mapping
            switch_state = raw(switch)
            return ExportMember(
                switch,
                {"on": True, "off": False}.get(switch_state),
                raw(grid, age=120) == "on",
                raw(mode),
                self._fresh_power_w(cap, GROUP_READBACK_MAX_AGE_S) if cap else None,
            )

        d1, d2 = member_device(first), member_device(second)
        m1, m2 = make_member(first), make_member(second)
        measured_export = self._as_float(data.get("pro_grid_export_w"), None)
        if (
            d1 and d2 and d1 != d2 and math.isfinite(limit) and limit > 0
            and measured_export is not None and math.isfinite(measured_export) and measured_export > limit
        ):
            store["pro_group_stop_until"] = now_ts + GROUP_EXPORT_RECOVERY_S

        if not d1 or not d2 or d1 == d2:
            decision = ExportDecision(
                "BŁĘDNA KONFIGURACJA",
                "Przypisz Solar Sell, tryb, licznik obecności sieci i limit do dwóch odrębnych urządzeń Deye",
            )
        else:
            coverage = data.get("pro_grid_status") == "PODGLĄD"
            if data.get("pro_grid_source") == PRO_GRID_DEYE_SUM:
                # The two measurements must represent the two controlled
                # inverters, not any other sensors or a duplicated branch.
                readings = data.get("pro_grid_readings", {})
                coverage = coverage and len(readings) == 2 and {device_for(entity) for entity in readings} == {d1, d2}
            current_price_entity = str(data.get("sell_price_source_entity") or "")
            current_price_state = raw(current_price_entity, age=GROUP_PRICE_MAX_AGE_S)
            current_price = self._as_float(current_price_state, None)
            planned_price = self._as_float(data.get("sell_price"), None)
            price = None
            if (
                current_price is not None and planned_price is not None
                and math.isfinite(current_price) and math.isfinite(planned_price)
            ):
                price = min(current_price, planned_price)
            threshold = self._runtime_float("economic_good_sell_price", 0.55)
            decision = plan_group_export(
                (m1, m2),
                limit_w=limit,
                measured_export_w=measured_export,
                sell_price=price,
                minimum_price=threshold,
                daylight=raw("sun.sun") == "above_horizon",
                confirmed=coverage and self._conf_bool(CONF_PRO_GROUP_LIMITS_CONFIRMED, False),
                ready=(
                    data.get("safe_mode") == "OFF"
                    and not store.get("battery_trade", False)
                    and not store.get("profit_mode", False)
                    and not self._conf_bool(CONF_HUAWEI_AC_ENABLED, False)
                    and not data.get("huawei_ac_enabled", False)
                ),
                recovery=now_ts < store.get("pro_group_stop_until", 0),
            )

        commands = decision.commands
        if d1 and d2 and d1 != d2 and not decision.allowed:
            # A stale cached "on" is not sufficient to permit export, but
            # it is sufficient to attempt a stop on the mapped device.
            stop_targets = set(commands)
            for member in (m1, m2):
                last = self.hass.states.get(member.switch)
                if last is not None and last.state == "on":
                    stop_targets.add((member.switch, False))
            commands = tuple(sorted(stop_targets))
        command_text = " | ".join(f"{entity}: {'ON' if turn_on else 'OFF'}" for entity, turn_on in commands)
        data.update({
            "mode": "SAFE_MODE" if data.get("safe_mode") == "ON" else "PRO_GROUP_PV_EXPORT",
            "reason": decision.reason,
            "pro_group_status": decision.status,
            "pro_group_reason": decision.reason,
            "pro_group_limit_w": limit if math.isfinite(limit) else None,
            "pro_group_budget_w": decision.budget_w,
            "pro_group_members": {
                member.switch: {"cap_w": member.cap_w, "solar_sell": member.on, "work_mode": member.work_mode}
                for member in (m1, m2) if member.switch
            },
            "pro_group_allowed": list(decision.allowed),
            "pro_group_plan": command_text or "Brak komend",
            "inverter_control_enabled": control,
            "inverter_control_dry_run": "ON" if dry_run else "OFF",
            "inverter_control_config_source": "HomeOn Pro — wspólna zgoda Solar Sell",
            "inverter_control_executor_mode": "PRO_GROUP_PV_EXPORT",
            "inverter_control_action": decision.reason,
            "inverter_control_safe_export_limit_w": decision.budget_w,
            "inverter_control_safe_to_sell_kwh": 0.0,
            "inverter_control_last_run": now.strftime("%Y-%m-%d %H:%M:%S"),
            "inverter_deye_plan": command_text or "Brak komend",
            "deye_driver_safety_status": "DISABLED" if not control else "DRY_RUN" if dry_run else "GROUP",
            "deye_driver_block_reason": decision.reason,
            "deye_command_confirmation": "IDLE",
        })
        if not control or dry_run or not commands:
            data["inverter_control_last_result"] = (
                "Sterowanie wyłączone" if not control else f"DRY-RUN: {command_text or 'brak komend'}"
                if dry_run else "Brak zmian do wysłania"
            )
            return data

        actions: list[str] = []
        for entity, turn_on in commands:
            # Recheck the live toggle after any awaited command. A switch
            # change or reload requested during this refresh applies immediately.
            live_store = self.hass.data.get(DOMAIN, {}).get(self.entry.entry_id)
            if (
                live_store is not store or not self._conf_bool(CONF_PRO_GROUP_ENABLED, False)
                or not store.get("enabled", True) or store.get("dry_run", True)
                or not store.get("inverter_control", False)
            ):
                break
            # Never delay a stop because of an earlier start request.
            if turn_on:
                # Allow time for Deye to report a previous command; do not
                # retry every poll or open both outputs in one refresh.
                min_interval = max(30.0, self._runtime_float("deye_min_command_interval_seconds", 120.0))
                if now_ts - store.get("pro_group_last_start", 0) < min_interval:
                    data["inverter_control_last_result"] = "Oczekuję na aktualny odczyt przed kolejną zgodą"
                    return data
                store["pro_group_last_start"] = now_ts
            await self._async_set_switch(entity, turn_on, actions)
        failed = any("BŁĄD" in action or "brak encji" in action for action in actions)
        data["inverter_control_last_result"] = " | ".join(actions) or "Przerwano — zmieniono konfigurację sterowania"
        data["deye_command_confirmation"] = "NOT_APPLIED" if failed else "SENT" if actions else "IDLE"
        data["deye_driver_safety_status"] = "COMMAND_ERROR" if failed else "GROUP"
        if failed:
            data["pro_group_status"] = "BŁĄD POLECENIA"
        return data

    async def _async_update_data(self) -> dict:
        store = self.hass.data.get(DOMAIN, {}).get(self.entry.entry_id, {})
        enabled = bool(store.get("enabled", True))
        dry_run = bool(store.get("dry_run", True))


        battery_capacity_kwh = self._conf_float(CONF_BATTERY_CAPACITY_KWH, DEFAULT_BATTERY_CAPACITY_KWH)
        min_soc = self._conf_float(CONF_MIN_SOC, DEFAULT_MIN_SOC)
        emergency_soc = self._conf_float(CONF_EMERGENCY_SOC, DEFAULT_EMERGENCY_SOC)
        night_consumption_kwh = self._conf_float(CONF_NIGHT_CONSUMPTION_KWH, DEFAULT_NIGHT_CONSUMPTION_KWH)
        night_safety_margin = self._conf_float(CONF_NIGHT_SAFETY_MARGIN, DEFAULT_NIGHT_SAFETY_MARGIN)
        min_night_reserve_soc = self._conf_float(CONF_MIN_NIGHT_RESERVE_SOC, DEFAULT_MIN_NIGHT_RESERVE_SOC)


        battery_discharge_positive = self._conf_bool(CONF_BATTERY_DISCHARGE_POSITIVE, True)
        grid_import_positive = self._conf_bool(CONF_GRID_IMPORT_POSITIVE, True)

        soc = self._state_float_by_key(CONF_SOC_SENSOR)
        battery_power = self._state_float_by_key(CONF_BATTERY_POWER_SENSOR)
        pv_power = self._state_float_by_key(CONF_PV_POWER_SENSOR)
        load_power = self._state_float_by_key(CONF_LOAD_POWER_SENSOR)
        grid_power = self._state_float_by_key(CONF_GRID_POWER_SENSOR)
        grid_connected, grid_connection_status, grid_connection_source = (
            self._grid_connection_state()
        )
        off_grid_active = grid_connected is False
        battery_voltage = self._battery_voltage_state()
        battery_voltage_low_lock = bool(battery_voltage.get("low_lock", False))
        battery_voltage_high_lock = bool(battery_voltage.get("high_lock", False))

        buy_price_entities = self._price_entity_ids(
            CONF_BUY_PRICE_SENSOR,
            DEFAULT_PSTRYK_BUY_PRICE_SENSOR,
            DEFAULT_PSTRYK_BUY_PRICE_TOMORROW_SENSOR,
        )
        sell_price_entities = self._price_entity_ids(
            CONF_SELL_PRICE_SENSOR,
            DEFAULT_PSTRYK_SELL_PRICE_SENSOR,
            DEFAULT_PSTRYK_SELL_PRICE_TOMORROW_SENSOR,
        )
        buy_price = self._state_float_by_entity(buy_price_entities[0])
        sell_price_sensor_state = self._state_float_by_entity(sell_price_entities[0])

        today_forecast, tomorrow_forecast, pv_forecast_status, pv_forecast_sources = self._pv_forecast_inputs()
        pv_today = today_forecast or 0.0
        pv_tomorrow = tomorrow_forecast or 0.0

        sell_stats = self._price_stats_from_entity(
            sell_price_entities,
            sell_price_sensor_state,
        )
        sell_price = self._as_float(
            sell_stats.get("effective_sell_price"),
            sell_price_sensor_state,
        ) or 0.0

        if battery_discharge_positive:
            battery_discharge_w = max(battery_power, 0.0)
            battery_charge_w = max(-battery_power, 0.0)
            battery_status = "Rozładowanie" if battery_power > 20 else "Ładowanie" if battery_power < -20 else "Postój"
        else:
            battery_discharge_w = max(-battery_power, 0.0)
            battery_charge_w = max(battery_power, 0.0)
            battery_status = "Rozładowanie" if battery_power < -20 else "Ładowanie" if battery_power > 20 else "Postój"

        if grid_import_positive:
            grid_import_w = max(grid_power, 0.0)
            grid_export_w = max(-grid_power, 0.0)
            grid_status = "Import" if grid_power > 20 else "Eksport" if grid_power < -20 else "Zero"
        else:
            grid_import_w = max(-grid_power, 0.0)
            grid_export_w = max(grid_power, 0.0)
            grid_status = "Import" if grid_power < -20 else "Eksport" if grid_power > 20 else "Zero"

        if off_grid_active:
            grid_import_w = 0.0
            grid_export_w = 0.0
            grid_status = "OFF-GRID"

        installation_type = str(
            self._conf_value(CONF_INSTALLATION_TYPE, DEFAULT_INSTALLATION_TYPE)
            or DEFAULT_INSTALLATION_TYPE
        ).strip().lower()
        inverter_load_power_raw = load_power
        ct_balanced_load_power = max(
            0.0,
            pv_power
            + grid_import_w
            + battery_discharge_w
            - grid_export_w
            - battery_charge_w,
        )
        if installation_type == INSTALLATION_TYPE_LOAD:
            # With Zero Export To Load every consumer is behind LOAD. Deye can
            # report a small negative value around zero; retain the raw value
            # for diagnostics while using zero for planning and learning.
            load_power = max(0.0, inverter_load_power_raw)
            load_power_source = "LOAD"
        else:
            # LOAD does not include appliances connected on the GRID side.
            # CT clamps see them, so use the larger value for planning.
            load_power = max(inverter_load_power_raw, ct_balanced_load_power)
            load_power_source = "BILANS_CT"




        # HOMEON_DATA_QUALITY_START
        data_quality_errors: list[str] = []
        data_quality_warnings: list[str] = []

        def _check_required_number(
            label: str,
            key: str,
            min_v: float | None = None,
            max_v: float | None = None,
            entity_id_override: str | None = None,
        ) -> float | None:
            entity_id = entity_id_override or self._conf_value(key)

            if not entity_id:
                data_quality_errors.append(f"{label}: brak konfiguracji encji")
                return None

            state = self.hass.states.get(entity_id)

            if state is None:
                data_quality_errors.append(f"{label}: brak encji {entity_id}")
                return None

            raw = state.state

            if raw in (None, "", "unknown", "unavailable", "none", "None", "null"):
                data_quality_errors.append(f"{label}: stan {raw}")
                return None

            value = self._state_float_by_entity(entity_id, None)

            if value is None:
                data_quality_errors.append(f"{label}: nie jest liczbą ({raw})")
                return None

            if min_v is not None and value < min_v:
                data_quality_errors.append(f"{label}: za mało {value:g} < {min_v:g}")
                return value

            if max_v is not None and value > max_v:
                data_quality_errors.append(f"{label}: za dużo {value:g} > {max_v:g}")
                return value

            return value

        _check_required_number("SOC", CONF_SOC_SENSOR, 0.0, 100.0)
        _check_required_number("Moc baterii", CONF_BATTERY_POWER_SENSOR, -200000.0, 200000.0)
        _check_required_number("Moc PV", CONF_PV_POWER_SENSOR, -1000.0, 200000.0)
        load_power_minimum = -100.0 if installation_type == INSTALLATION_TYPE_LOAD else 0.0
        _check_required_number("Moc domu", CONF_LOAD_POWER_SENSOR, load_power_minimum, 200000.0)
        if installation_type == INSTALLATION_TYPE_LOAD and -100.0 <= inverter_load_power_raw < 0.0:
            data_quality_warnings.append(
                f"Moc LOAD {inverter_load_power_raw:g} W została skorygowana do 0 W"
            )
        if not off_grid_active:
            _check_required_number("Moc sieci", CONF_GRID_POWER_SENSOR, -200000.0, 200000.0)
        _check_required_number("Cena zakupu", CONF_BUY_PRICE_SENSOR, -5.0, 5.0, buy_price_entities[0])
        _check_required_number("Cena sprzedaży", CONF_SELL_PRICE_SENSOR, -5.0, 5.0, sell_price_entities[0])

        if battery_capacity_kwh <= 0:
            data_quality_errors.append(f"Pojemność magazynu jest niepoprawna: {battery_capacity_kwh:g} kWh")

        if min_soc < 0 or min_soc > 100:
            data_quality_errors.append(f"Minimalny SOC poza zakresem: {min_soc:g}%")

        if emergency_soc < 0 or emergency_soc > 100:
            data_quality_errors.append(f"Awaryjny SOC poza zakresem: {emergency_soc:g}%")

        if emergency_soc > min_soc:
            data_quality_warnings.append("Awaryjny SOC jest wyższy niż minimalny SOC")

        configured_night_with_margin_kwh = night_consumption_kwh * night_safety_margin
        if battery_capacity_kwh > 0 and configured_night_with_margin_kwh >= battery_capacity_kwh:
            data_quality_warnings.append(
                f"Zużycie nocne z zapasem ({configured_night_with_margin_kwh:.1f} kWh) "
                f"przekracza pojemność magazynu ({battery_capacity_kwh:.1f} kWh); "
                "rezerwa nocna może ograniczyć cele SOC do 95%"
            )

        if pv_power < -100:
            data_quality_warnings.append(f"Moc PV jest ujemna: {pv_power:.0f} W")

        if buy_price == 0 and sell_price == 0:
            data_quality_warnings.append("Cena zakupu i sprzedaży wynosi 0 — sprawdź sensor taryfy")

        if self._conf_value(CONF_GRID_CONNECTION_SENSOR) and grid_connected is None:
            data_quality_warnings.append(grid_connection_source)
        if battery_voltage.get("configured", False) and not battery_voltage.get("available", False):
            data_quality_warnings.append(str(battery_voltage.get("reason", "Brak napięcia baterii")))
        elif battery_voltage.get("status") in {"WYMAGA KONFIGURACJI", "BŁĘDNE PROGI"}:
            data_quality_warnings.append(str(battery_voltage.get("reason", "Sprawdź progi napięcia baterii")))

        data_quality_score = max(
            0.0,
            min(
                100.0,
                100.0 - len(data_quality_errors) * 25.0 - len(data_quality_warnings) * 8.0,
            ),
        )

        safe_mode_active = bool(data_quality_errors)

        if safe_mode_active:
            data_quality_status = "BŁĄD"
            safe_mode_reason = " | ".join(data_quality_errors)[:240]
            safe_mode_action = "Blokuję handel baterią i wymuszone sterowanie. Dozwolone tylko bezpieczne ograniczenia falownika."
        elif data_quality_warnings:
            data_quality_status = "OSTRZEŻENIE"
            safe_mode_reason = "Brak aktywnego SAFE_MODE"
            safe_mode_action = "Dane działają, ale wymagają kontroli: " + " | ".join(data_quality_warnings)[:180]
        else:
            data_quality_status = "OK"
            safe_mode_reason = "Brak błędów danych"
            safe_mode_action = "Normalna praca EMS"

        if not safe_mode_active:
            self._homeon_last_data_ok = dt_util.now().strftime("%Y-%m-%d %H:%M:%S")

        data_quality_last_ok = getattr(self, "_homeon_last_data_ok", "-")
        # HOMEON_DATA_QUALITY_END
        # HOMEON_HOME_BATTERY_PRIORITY_START
        battery_trade_enabled = bool(store.get("battery_trade", False))
        profit_mode_enabled = bool(store.get("profit_mode", False))
        home_battery_load_w = min(max(load_power, 0.0), max(battery_discharge_w, 0.0))
        home_battery_protection_active = bool(
            not battery_trade_enabled
            and home_battery_load_w > 250.0
            and load_power > 300.0
        )

        if home_battery_protection_active:
            home_battery_protection_reason = (
                f"Bateria aktualnie zasila gospodarstwo domowe: około {home_battery_load_w:.0f} W. "
                "HomeOn nie zmienia nastaw baterii ani trybu Deye, aby nie zaburzyć autokonsumpcji."
            )
        elif not battery_trade_enabled:
            home_battery_protection_reason = (
                "Tryb handlu baterią jest wyłączony — HomeOn nie będzie sprzedawał energii z magazynu."
            )
        else:
            home_battery_protection_reason = (
                "Ochrona domu nie blokuje sterowania — bateria nie zasila teraz istotnie gospodarstwa "
                "albo tryb handlu baterią został świadomie włączony."
            )
        # HOMEON_HOME_BATTERY_PRIORITY_END
        night_reserve_soc = max(
            min_night_reserve_soc,
            min(100.0, (night_consumption_kwh * night_safety_margin / max(battery_capacity_kwh, 0.1)) * 100.0),
        )

        # HOMEON_ADAPTIVE_TARGETS_START
        monthly_full_charge = await monthly_full_charge_state(
            self,
            soc,
            enabled and bool(store.get("monthly_full_charge", True)),
        )
        learn = getattr(self, "_homeon_learning", {})
        if not isinstance(learn, dict):
            learn = {}

        learning_hours = self._as_float(learn.get("runtime_hours"), 0.0) or 0.0
        learning_weight = min(1.0, max(0.0, learning_hours / 24.0))

        avg_load_w = self._as_float(learn.get("avg_load_w"), load_power) or load_power
        avg_night_load_w = self._as_float(learn.get("avg_night_load_w"), avg_load_w) or avg_load_w

        hourly_profile = learn.get("hourly_profile")
        if not isinstance(hourly_profile, dict):
            hourly_profile = {}
        learned_night_profile_kwh = 0.0
        reserve_ready_by_hour = 6
        early_load_threshold_w = max(1000.0, avg_night_load_w * 1.5)
        for hour in (*range(22, 24), *range(0, 6)):
            bucket = hourly_profile.get(f"{hour:02d}")
            if isinstance(bucket, dict):
                profile_load_w = max(
                    0.0,
                    self._as_float(bucket.get("avg_load_w"), 0.0) or 0.0,
                )
                profile_ct_balance_w = max(
                    0.0,
                    (self._as_float(bucket.get("avg_pv_w"), 0.0) or 0.0)
                    + (self._as_float(bucket.get("avg_grid_import_w"), 0.0) or 0.0)
                    + (self._as_float(bucket.get("avg_battery_discharge_w"), 0.0) or 0.0)
                    - (self._as_float(bucket.get("avg_grid_export_w"), 0.0) or 0.0)
                    - (self._as_float(bucket.get("avg_battery_charge_w"), 0.0) or 0.0)
                )
                learned_night_profile_kwh += max(
                    profile_load_w,
                    profile_ct_balance_w,
                ) / 1000.0
                # A repeatable large early-morning load (for example a heat
                # pump at 03:00) moves the charging deadline ahead of it.
                if 0 <= hour < reserve_ready_by_hour and max(
                    profile_load_w,
                    profile_ct_balance_w,
                ) >= early_load_threshold_w:
                    reserve_ready_by_hour = hour

        configured_night_kwh = max(0.0, night_consumption_kwh * night_safety_margin)
        learned_night_kwh = max(
            0.0,
            avg_night_load_w * 8.0 / 1000.0 * night_safety_margin,
            learned_night_profile_kwh * night_safety_margin,
        )

        target_expected_night_consumption_kwh = (
            configured_night_kwh * (1.0 - learning_weight)
            + learned_night_kwh * learning_weight
        )

        fallback_daily_kwh = max(
            night_consumption_kwh * 2.4,
            max(0.0, load_power) * 24.0 / 1000.0,
        )

        learned_daily_kwh = max(0.0, avg_load_w * 24.0 / 1000.0)

        target_expected_24h_consumption_kwh = (
            fallback_daily_kwh * (1.0 - learning_weight)
            + learned_daily_kwh * learning_weight
        )

        pv_forecast_factor = min(1.35, max(0.35, self._as_float(learn.get("pv_forecast_factor"), 1.0) or 1.0))
        local_hour = dt_util.now().hour
        pv_today_for_control = max(0.0, pv_today * pv_forecast_factor)
        pv_tomorrow_for_control = max(0.0, pv_tomorrow * pv_forecast_factor)
        pv_reserve_forecast_kwh, pv_reserve_forecast_day = self._reserve_pv_forecast(
            pv_today,
            pv_tomorrow,
            pv_forecast_factor,
            local_hour,
        )
        pv_coverage_ratio = pv_reserve_forecast_kwh / max(target_expected_24h_consumption_kwh, 0.1)

        if pv_coverage_ratio >= 1.15:
            target_weather_class = "PV bardzo dobre"
            weather_factor = 0.10
            pv_target_soc = 58.0
        elif pv_coverage_ratio >= 0.80:
            target_weather_class = "PV dobre"
            weather_factor = 0.30
            pv_target_soc = 68.0
        elif pv_coverage_ratio >= 0.45:
            target_weather_class = "PV średnie"
            weather_factor = 0.60
            pv_target_soc = 80.0
        else:
            target_weather_class = "PV słabe"
            weather_factor = 1.00
            pv_target_soc = 90.0

        forecast_deficit_kwh = max(
            0.0,
            target_expected_24h_consumption_kwh - pv_reserve_forecast_kwh,
        )

        target_required_reserve_kwh = (
            target_expected_night_consumption_kwh
            + forecast_deficit_kwh * weather_factor
            + 1.0
        )

        target_required_reserve_kwh = min(
            max(target_required_reserve_kwh, 0.0),
            battery_capacity_kwh,
        )

        night_reserve_soc = max(
            min_night_reserve_soc,
            target_expected_night_consumption_kwh / max(battery_capacity_kwh, 0.1) * 100.0,
        )

        night_reserve_soc = min(
            95.0,
            max(min_soc, night_reserve_soc),
        )

        target_required_reserve_soc = target_required_reserve_kwh / max(battery_capacity_kwh, 0.1) * 100.0

        discharge_target_soc = min(
            95.0,
            max(min_soc, night_reserve_soc, target_required_reserve_soc),
        )

        morning_target_soc = min(
            95.0,
            max(night_reserve_soc, discharge_target_soc),
        )

        # The trading target may include tomorrow's weather deficit and can be
        # deliberately conservative. Self-consumption only needs a hard floor
        # that protects the energy required until morning.
        self_use_reserve_soc = min(
            95.0,
            max(min_soc, night_reserve_soc),
        )

        # The reserve is saved for the night, not frozen throughout it.  From
        # 20:00 until 09:00 normal Zero Export To CT operation may consume it
        # to the configured minimum SOC. Time of Use protects that hard floor
        # without reducing the configured battery discharge current.
        night_self_use_active = bool(local_hour >= 20 or local_hour < 9)

        charge_target_soc = min(
            95.0,
            max(morning_target_soc + 5.0, pv_target_soc),
        )

        target_pv_coverage_percent = min(300.0, max(0.0, pv_coverage_ratio * 100.0))

        if learning_weight >= 0.80:
            target_source = "Nauka EMS"
        elif learning_weight > 0.05:
            target_source = "Nauka EMS + konfiguracja"
        else:
            target_source = "Konfiguracja startowa"

        target_reason = (
            f"{target_weather_class}: PV {pv_reserve_forecast_day} po korekcie "
            f"{pv_reserve_forecast_kwh:.1f} kWh, "
            f"prognoza zużycia {target_expected_24h_consumption_kwh:.1f} kWh, "
            f"noc {target_expected_night_consumption_kwh:.1f} kWh, "
            f"rezerwa {target_required_reserve_kwh:.1f} kWh, "
            f"cel ładowania {charge_target_soc:.0f}%"
        )[:240]
        # HOMEON_ADAPTIVE_TARGETS_END

        # HOMEON_PV_REALITY_START
        pv_reality = self._pv_reality_data(pv_power)
        pv_reality_lock = bool(pv_reality.get("lock", False))

        if pv_reality_lock:
            discharge_target_soc = min(
                95.0,
                max(discharge_target_soc, night_reserve_soc, 75.0),
            )
            morning_target_soc = min(
                95.0,
                max(morning_target_soc, discharge_target_soc),
            )
            charge_target_soc = min(
                95.0,
                max(charge_target_soc, morning_target_soc + 5.0, 85.0),
            )
            target_reason = (
                target_reason
                + " | Korekta z realnej produkcji PV: "
                + str(pv_reality.get("reason", "PV słabe"))
            )[:240]

        if monthly_full_charge.get("due", False):
            charge_target_soc = 100.0
            target_reason = (
                target_reason
                + " | Miesięczny cykl pełnego ładowania ustawia cel 100%."
            )[:240]
        # HOMEON_PV_REALITY_END

        # HOMEON_NEGATIVE_PRICE_WINDOW_START
        negative_price_plan = self._negative_price_plan(
            buy_price_entities,
            buy_price,
            sell_price,
            soc,
            battery_capacity_kwh,
            load_power,
            avg_load_w,
            pv_reality,
            battery_trade_enabled,
            sell_stats,
        )

        pv_low_price_plan = self._pv_low_price_window_plan(
            sell_price_entities,
            sell_price,
            pv_today_for_control,
            battery_capacity_kwh,
            soc,
            pv_power,
            load_power,
            battery_trade_enabled,
            charge_target_soc,
            self._as_float(learn.get("daily_pv_kwh"), 0.0) or 0.0,
        )

        stored_grid_charge_kwh = max(
            0.0,
            self._as_float(learn.get("stored_grid_charge_kwh"), 0.0) or 0.0,
        )
        stored_grid_charge_cost = max(
            0.0,
            self._as_float(learn.get("stored_grid_charge_cost_pln_per_kwh"), 0.0) or 0.0,
        )
        profit_recharge_pending = bool(learn.get("profit_recharge_pending", False))
        profit_recharge_target_soc = min(
            95.0,
            max(
                min_soc,
                self._as_float(learn.get("profit_recharge_target_soc"), 0.0) or 0.0,
            ),
        )
        profit_recharge_max_buy_price = max(
            0.0,
            self._as_float(learn.get("profit_recharge_max_buy_price"), 0.0) or 0.0,
        )
        profit_mode_plan = self._profit_mode_plan(
            buy_price_entities,
            sell_price_entities,
            buy_price,
            sell_price,
            soc,
            battery_capacity_kwh,
            max(discharge_target_soc, night_reserve_soc),
            pv_today_for_control,
            self._as_float(learn.get("daily_pv_kwh"), 0.0) or 0.0,
            target_expected_24h_consumption_kwh,
            self._as_float(learn.get("daily_load_kwh"), 0.0) or 0.0,
            min_soc,
            pv_power,
            load_power,
            profit_mode_enabled and battery_trade_enabled,
            stored_grid_charge_kwh,
            stored_grid_charge_cost,
        )

        # `_cheap_grid_charge_plan` adds forecast consumption up to the
        # charging deadline.  Passing the complete morning reserve here used
        # to count night consumption twice and could force a 95% target even
        # with a strong PV forecast.  The base target now contains only the
        # energy that must remain after the bridge period.
        expected_night_consumption_soc = (
            target_expected_night_consumption_kwh
            / max(battery_capacity_kwh, 0.1)
            * 100.0
        )
        cheap_charge_target_soc = min(
            95.0,
            max(
                min_soc + 3.0,
                morning_target_soc - expected_night_consumption_soc,
            ),
        )
        # With a good calibrated forecast it is safe to compare the night
        # price with daytime hours.  A learned large load before sunrise is
        # still protected by the predictive bridge-charge logic.
        economic_charge_ready_by_hour = (
            16 if pv_coverage_ratio >= 0.80 else reserve_ready_by_hour
        )
        grid_charge_caps = []
        measured_voltage_v = float(battery_voltage.get("voltage", 0.0))
        configured_charge_current_a = self._runtime_float("inverter_charge_current_a", HOMEON_CHARGE_CURRENT_A)
        if battery_voltage.get("available") and measured_voltage_v > 0.0 and configured_charge_current_a > 0.0:
            grid_charge_caps.append(measured_voltage_v * configured_charge_current_a / 1000.0)
        planning_power_kw = self._runtime_float("grid_charge_planning_power_kw", 0.0)
        if planning_power_kw > 0.0:
            grid_charge_caps.append(planning_power_kw)

        cheap_grid_charge_plan = self._cheap_grid_charge_plan(
            buy_price_entities,
            buy_price,
            soc,
            cheap_charge_target_soc,
            battery_capacity_kwh,
            economic_charge_ready_by_hour,
            min_soc,
            max(avg_night_load_w, load_power - pv_power, 200.0),
            hourly_profile,
            charge_power_limit_kw=min(grid_charge_caps, default=0.0),
        )
        profit_recharge_plan: dict[str, Any] = {
            "schedule_available": False,
            "charge_now": False,
            "windows": "brak",
            "grid_charge_target_soc": profit_recharge_target_soc,
            "missing_kwh": 0.0,
            "reason": "Brak oczekującego odtworzenia energii po sprzedaży.",
        }
        if profit_recharge_pending and soc + 0.5 < profit_recharge_target_soc:
            profit_recharge_plan = self._cheap_grid_charge_plan(
                buy_price_entities,
                buy_price,
                soc,
                profit_recharge_target_soc,
                battery_capacity_kwh,
                reserve_ready_by_hour,
                min_soc,
                max(avg_night_load_w, load_power - pv_power, 200.0),
                hourly_profile,
            )
            if (
                profit_recharge_plan.get("charge_now", False)
                and profit_recharge_max_buy_price > 0.0
                and buy_price > profit_recharge_max_buy_price + 0.01
            ):
                profit_recharge_plan["charge_now"] = False
                profit_recharge_plan["reason"] = (
                    f"Nie odkupuję jeszcze energii: cena {buy_price:.3f} PLN/kWh "
                    f"przekracza opłacalny limit {profit_recharge_max_buy_price:.3f} PLN/kWh."
                )

        monthly_full_charge_plan: dict[str, Any] = {
            "schedule_available": False,
            "charge_now": False,
            "windows": "brak",
            "missing_kwh": max(
                0.0,
                battery_capacity_kwh * (100.0 - soc) / 100.0,
            ),
            "reason": str(monthly_full_charge.get("reason", "-")),
        }
        if monthly_full_charge.get("due", False):
            monthly_full_charge_plan = self._cheap_grid_charge_plan(
                buy_price_entities,
                buy_price,
                soc,
                100.0,
                battery_capacity_kwh,
                6,
                min_soc,
                max(avg_night_load_w, load_power - pv_power, 200.0),
                hourly_profile,
                maximum_target_soc=100.0,
            )

        # During daylight, do not buy energy when the live PV surplus or the
        # calibrated remaining forecast can rebuild the missing reserve.  The
        # emergency and negative-price modes are evaluated separately and keep
        # their higher priority.
        pv_produced_today_kwh = max(
            0.0,
            self._as_float(learn.get("daily_pv_kwh"), 0.0) or 0.0,
        )
        load_consumed_today_kwh = max(
            0.0,
            self._as_float(learn.get("daily_load_kwh"), 0.0) or 0.0,
        )
        remaining_pv_today_kwh = max(0.0, pv_today_for_control - pv_produced_today_kwh)
        remaining_home_today_kwh = max(
            0.0,
            target_expected_24h_consumption_kwh - load_consumed_today_kwh,
        )
        forecast_pv_surplus_for_charge_kwh = max(
            0.0,
            remaining_pv_today_kwh - remaining_home_today_kwh,
        )
        live_pv_surplus_for_charge_w = max(0.0, pv_power - load_power)
        cheap_charge_missing_kwh = max(
            0.0,
            self._as_float(cheap_grid_charge_plan.get("missing_kwh"), 0.0) or 0.0,
        )
        grid_charge_blocked_by_pv = bool(
            6 <= local_hour < 18
            and soc > emergency_soc + 1.0
            and (
                live_pv_surplus_for_charge_w >= 500.0
                or (
                    (self._as_float(pv_reality.get("score"), 0.0) or 0.0) >= 50.0
                    and forecast_pv_surplus_for_charge_kwh
                    >= cheap_charge_missing_kwh + 0.5
                )
            )
        )
        grid_savings_windows = []
        if (
            not off_grid_active and not data_quality_errors
            and not battery_voltage_high_lock and not battery_voltage_low_lock
            and soc > emergency_soc and configured_charge_current_a > 0.0
        ):
            grid_savings_windows = self._grid_savings_plan(
                buy_price_entities, buy_price,
                soc=soc, capacity_kwh=battery_capacity_kwh,
                floor_soc=max(min_soc, emergency_soc) + 3.0,
                charge_kw=cheap_grid_charge_plan["estimated_charge_kw"],
                load_kw=max(0.0, target_expected_24h_consumption_kwh / 24.0),
                hourly_profile=hourly_profile,
                pv_today_kwh=remaining_pv_today_kwh if today_forecast is not None and today_forecast >= 0.0 else None,
                pv_tomorrow_kwh=pv_tomorrow_for_control if tomorrow_forecast is not None and tomorrow_forecast >= 0.0 else None,
            )
        local_now = dt_util.as_local(dt_util.now())
        current_slot_ts = local_now.replace(minute=0, second=0, microsecond=0).timestamp()
        economical_slot_kwh = next(
            (kwh for slot, kwh in grid_savings_windows if slot.start.timestamp() == current_slot_ts), 0.0,
        )
        economical_target = min(95.0, soc + economical_slot_kwh / max(battery_capacity_kwh, 0.1) * 100.0)
        if not grid_charge_blocked_by_pv and economical_target >= soc + 1.0 and not (
            cheap_grid_charge_plan.get("bridge_charge_only", False)
            or cheap_grid_charge_plan.get("recover_missed_reserve_now", False)
        ):
            reserve_target = cheap_grid_charge_plan["grid_charge_target_soc"] if cheap_grid_charge_plan["charge_now"] else soc
            reserve_slot_kwh = cheap_grid_charge_plan["current_slot_charge_kwh"] if cheap_grid_charge_plan["charge_now"] else 0.0
            cheap_grid_charge_plan["charge_now"] = True
            cheap_grid_charge_plan["grid_charge_target_soc"] = max(economical_target, reserve_target)
            cheap_grid_charge_plan["current_slot_charge_kwh"] = max(economical_slot_kwh, reserve_slot_kwh)
            cheap_grid_charge_plan["reason"] = (
                f"Tani zakup dla domu przed droższymi godzinami: {economical_slot_kwh:.2f} kWh "
                f"do magazynu; cel tego okna "
                f"{cheap_grid_charge_plan['grid_charge_target_soc']:.1f}% po uwzględnieniu PV i strat."
            )
        if grid_charge_blocked_by_pv and cheap_grid_charge_plan.get("charge_now", False):
            cheap_grid_charge_plan["charge_now"] = False
            cheap_grid_charge_plan["reason"] = (
                f"Nie ładuję z sieci: bieżąca nadwyżka PV "
                f"{live_pv_surplus_for_charge_w:.0f} W, prognozowana energia dostępna "
                f"na magazyn {forecast_pv_surplus_for_charge_kwh:.2f} kWh"
            )
        if grid_charge_blocked_by_pv and profit_recharge_plan.get("charge_now", False):
            profit_recharge_plan["charge_now"] = False
            profit_recharge_plan["reason"] = (
                f"Nie odkupuję energii z sieci: PV może odtworzyć magazyn; "
                f"bieżąca nadwyżka {live_pv_surplus_for_charge_w:.0f} W."
            )
        profit_mode_plan["prepare_charge"] = bool(
            profit_recharge_pending
            and profit_recharge_plan.get("charge_now", False)
        )

        monthly_missing_kwh = max(
            0.0,
            battery_capacity_kwh * (100.0 - soc) / 100.0,
        )
        monthly_pv_can_finish = bool(
            6 <= local_hour < 18
            and (self._as_float(pv_reality.get("score"), 0.0) or 0.0) >= 50.0
            and forecast_pv_surplus_for_charge_kwh >= monthly_missing_kwh + 0.5
        )
        monthly_fallback_night = bool(
            monthly_full_charge.get("due", False)
            and not monthly_full_charge_plan.get("schedule_available", False)
            and dt_util.as_local(dt_util.now()).day >= 7
            and 1 <= local_hour < 5
        )
        monthly_grid_charge_now = bool(
            monthly_full_charge.get("due", False)
            and (
                monthly_full_charge_plan.get("charge_now", False)
                or monthly_fallback_night
            )
            and not monthly_pv_can_finish
        )
        monthly_pv_charge_now = bool(
            monthly_full_charge.get("due", False)
            and soc < 99.5
            and live_pv_surplus_for_charge_w > 50.0
        )
        if monthly_grid_charge_now:
            monthly_full_charge["status"] = "ŁADOWANIE Z SIECI"
            monthly_full_charge["reason"] = (
                "Realizuję miesięczny cykl do 100% w najtańszym wybranym oknie"
                if not monthly_fallback_night
                else "Brak harmonogramu cen — realizuję zaległy cykl do 100% w nocnym oknie zastępczym"
            )
        elif monthly_pv_charge_now:
            monthly_full_charge["status"] = "ŁADOWANIE Z PV"
            monthly_full_charge["reason"] = "Nadwyżka PV realizuje miesięczny cykl do 100% bez zakupu z sieci"
        elif monthly_full_charge.get("due", False):
            monthly_full_charge["status"] = "OCZEKIWANIE"
            monthly_full_charge["reason"] = (
                "Oczekuję na wybrane tanie okno lub wystarczającą nadwyżkę PV; "
                f"plan: {monthly_full_charge_plan.get('windows', 'brak')}"
            )[:240]
        if monthly_full_charge.get("due", False) and off_grid_active:
            monthly_full_charge["status"] = "WSTRZYMANE — OFF-GRID"
            monthly_full_charge["reason"] = "Brak sieci — cykl miesięczny czeka na powrót zasilania; priorytet ma bezpieczna praca OFF-GRID"
        elif monthly_full_charge.get("due", False) and safe_mode_active:
            monthly_full_charge["status"] = "WSTRZYMANE — SAFE MODE"
            monthly_full_charge["reason"] = "Cykl miesięczny czeka na poprawne dane instalacji"
        elif monthly_full_charge.get("due", False) and soc <= emergency_soc:
            monthly_full_charge["status"] = "WSTRZYMANE — TRYB AWARYJNY"
            monthly_full_charge["reason"] = "Najpierw odbudowuję rezerwę awaryjną; cykl do 100% pozostaje zaplanowany"
        # HOMEON_NEGATIVE_PRICE_WINDOW_END

        available_to_sell_kwh = max(0.0, battery_capacity_kwh * (soc - discharge_target_soc) / 100.0)
        battery_energy_kwh = max(0.0, battery_capacity_kwh * soc / 100.0)
        free_space_kwh = max(0.0, battery_capacity_kwh * (100.0 - soc) / 100.0)
        energy_to_charge_target_kwh = max(0.0, battery_capacity_kwh * (charge_target_soc - soc) / 100.0)
        energy_above_morning_target_kwh = max(0.0, battery_capacity_kwh * (soc - morning_target_soc) / 100.0)

        deye_self_power = (
            pv_power
            + grid_import_w
            + battery_discharge_w
            - load_power
            - grid_export_w
            - battery_charge_w
        )

        if abs(deye_self_power) < 8:
            deye_self_power = 0.0

        deye_self_power = max(deye_self_power, 0.0)

        # HOMEON_ECONOMIC_PROFIT_START
        economic_good_sell_price = self._runtime_float("economic_good_sell_price", 0.55)
        economic_cheap_charge_price = self._runtime_float("economic_cheap_charge_price", 0.30)
        economic_negative_buy_price = self._runtime_float("economic_negative_buy_price", 0.0)
        economic_negative_sell_price = self._runtime_float("economic_negative_sell_price", 0.0)
        economic_expensive_buy_price = self._runtime_float("economic_expensive_buy_price", 0.55)
        economic_max_soc_after_negative_charge = self._runtime_float("economic_max_soc_after_negative_charge", 100.0)
        economic_battery_cycle_cost = self._runtime_float("economic_battery_cycle_cost", 0.15)
        economic_min_arbitrage_profit = self._runtime_float("economic_min_arbitrage_profit", 1.0)
        stored_energy_sale_floor = (
            stored_grid_charge_cost
            / max(
                0.50,
                self._runtime_float("battery_discharge_efficiency_percent", 94.0) / 100.0,
            )
            + economic_battery_cycle_cost
            if stored_grid_charge_kwh > 0.1
            else 0.0
        )

        best_window_sell_opportunity = bool(
            sell_stats.get("sell_now_best_before_morning", False)
            and sell_price > max(
                economic_negative_sell_price,
                economic_battery_cycle_cost,
                stored_energy_sale_floor - 0.01,
            )
        )
        # A fixed "good price" is not enough to deliberately discharge the
        # battery.  Battery export is allowed only in the best known sale
        # window.  Export of live PV surplus is evaluated separately below.
        sell_price_trigger = best_window_sell_opportunity
        best_sell_price = self._as_float(
            sell_stats.get("best_sell_price_before_morning"),
            sell_price,
        ) or sell_price
        best_sell_minutes = self._as_float(
            sell_stats.get("best_sell_minutes_before_morning"),
            0.0,
        ) or 0.0
        wait_for_better_sell = bool(
            not sell_stats.get("sell_now_best_before_morning", False)
            and 0.0 < best_sell_minutes <= 24.0 * 60.0
            and best_sell_price > sell_price + 0.01
            and available_to_sell_kwh > 0.3
            and battery_trade_enabled
        )
        if profit_mode_enabled:
            wait_for_better_sell = bool(
                profit_mode_plan.get("profitable", False)
                and not profit_mode_plan.get("sell_now", False)
                and float(profit_mode_plan.get("sale_energy_kwh", 0.0)) > 0.3
                and available_to_sell_kwh > 0.3
            )

        economic_estimated_sell_profit = max(
            0.0,
            available_to_sell_kwh * max(0.0, sell_price - economic_battery_cycle_cost),
        )
        pv_export_opportunity = bool(
            sell_price >= economic_good_sell_price
            and pv_power > max(1000.0, load_power + 500.0)
        )

        profit_safe_sale_kwh = max(
            0.0,
            self._as_float(profit_mode_plan.get("sale_energy_kwh"), 0.0) or 0.0,
        )
        profit_sale_above_reserve = bool(
            profit_mode_enabled and profit_safe_sale_kwh > 0.3
        )
        sell_ready = bool(
            (profit_mode_plan.get("sell_now", False) if profit_mode_enabled else sell_price_trigger)
            and (profit_sale_above_reserve or soc > discharge_target_soc + 1)
            and (not pv_reality_lock or profit_mode_enabled)
            and battery_trade_enabled
            and not home_battery_protection_active
            and not negative_price_plan.get("now", False)
            and sell_price > economic_negative_sell_price
            and (
                stored_grid_charge_kwh <= 0.1
                or sell_price >= stored_energy_sale_floor - 0.01
            )
            and (
                (
                    float(profit_mode_plan.get("expected_net_profit", 0.0))
                    >= economic_min_arbitrage_profit
                    if profit_mode_enabled
                    else economic_estimated_sell_profit >= economic_min_arbitrage_profit
                )
                or pv_export_opportunity
            )
        )

        if profit_mode_enabled:
            economic_sell_reason = str(profit_mode_plan.get("reason", "Tryb zarabiania analizuje ceny"))
        elif not battery_trade_enabled:
            economic_sell_reason = "Handel baterią OFF — HomeOn nie sprzedaje energii z magazynu"
        elif home_battery_protection_active:
            economic_sell_reason = "Bateria zasila dom — sprzedaż zablokowana przez ochronę domu"
        elif economic_estimated_sell_profit < economic_min_arbitrage_profit and not pv_export_opportunity:
            economic_sell_reason = f"Zysk {economic_estimated_sell_profit:.2f} PLN jest poniżej minimum {economic_min_arbitrage_profit:.2f} PLN"
        elif stored_grid_charge_kwh > 0.1 and sell_price < stored_energy_sale_floor - 0.01:
            economic_sell_reason = (
                f"Nie sprzedaję energii kupionej z sieci: cena {sell_price:.3f} PLN/kWh "
                f"jest niższa od progu opłacalności {stored_energy_sale_floor:.3f} PLN/kWh"
            )
        elif not sell_price_trigger:
            economic_sell_reason = f"Cena sprzedaży {sell_price:.3f} PLN/kWh jest poniżej progu {economic_good_sell_price:.3f} PLN/kWh"
        elif pv_reality_lock:
            economic_sell_reason = "PV Reality blokuje agresywne rozładowanie"
        elif best_window_sell_opportunity:
            economic_sell_reason = (
                f"Najlepsze opłacalne okno sprzedaży jest aktywne: "
                f"{sell_price:.3f} PLN/kWh, szacowany zysk {economic_estimated_sell_profit:.2f} PLN"
            )
        elif pv_export_opportunity:
            economic_sell_reason = (
                f"Sprzedaż dozwolona przez wysoką nadwyżkę PV: "
                f"produkcja {pv_power:.0f} W, dom {load_power:.0f} W"
            )
        else:
            economic_sell_reason = f"Sprzedaż ekonomicznie dozwolona: szacowany zysk {economic_estimated_sell_profit:.2f} PLN"
        # HOMEON_ECONOMIC_PROFIT_END

        if not enabled:
            mode = "DISABLED"
            reason = "HomeOn EMS jest wyłączony"
        elif off_grid_active:
            mode = "OFF_GRID"
            reason = (
                "Brak zasilania z sieci — PV zasila dom, a nadwyżka ładuje magazyn; "
                "handel i ładowanie z sieci są wyłączone"
            )
        elif safe_mode_active:
            mode = "SAFE_MODE"
            reason = safe_mode_reason
        elif battery_voltage_high_lock:
            mode = "BATTERY_VOLTAGE_HIGH"
            reason = str(battery_voltage.get("reason", "Wysokie napięcie baterii — zatrzymuję ładowanie"))
        elif battery_voltage_low_lock:
            mode = "BATTERY_VOLTAGE_LOW"
            reason = str(battery_voltage.get("reason", "Niskie napięcie baterii — blokuję rozładowanie"))
        elif soc <= emergency_soc:
            mode = "EMERGENCY_RESERVE"
            reason = "SOC jest poniżej poziomu awaryjnego"
        elif negative_price_plan.get("now", False) and soc < economic_max_soc_after_negative_charge:
            mode = "NEGATIVE_IMPORT"
            reason = str(negative_price_plan.get("reason", "Cena ujemna — ładuję magazyn i blokuję eksport"))
        elif negative_price_plan.get("prepare", False):
            mode = "PREPARE_NEGATIVE_PRICE_WINDOW"
            reason = str(negative_price_plan.get("reason", "Przygotowuję magazyn przed ceną ujemną"))
        elif (
            negative_price_plan.get("sell_block", False)
            and not pv_low_price_plan.get("charge_now", False)
        ):
            mode = "NEGATIVE_PRICE_EXPORT_BLOCK"
            reason = str(negative_price_plan.get("reason", "Cena sprzedaży ujemna — blokuję eksport"))
        elif buy_price <= economic_negative_buy_price and soc < economic_max_soc_after_negative_charge:
            mode = "NEGATIVE_IMPORT"
            reason = "Cena zakupu jest ujemna lub zerowa — opłaca się ładować"
        elif monthly_grid_charge_now:
            mode = "MONTHLY_FULL_CHARGE"
            reason = str(monthly_full_charge.get("reason", "Miesięczne ładowanie magazynu do 100%"))
        elif monthly_pv_charge_now:
            mode = "MONTHLY_FULL_CHARGE_PV"
            reason = str(monthly_full_charge.get("reason", "Miesięczne ładowanie magazynu z PV do 100%"))
        elif (
            sell_ready
            and profit_mode_enabled
        ):
            mode = "SELL_BATTERY_HIGH_PRICE"
            reason = str(
                profit_mode_plan.get(
                    "reason",
                    "Sprzedaję energię teraz; magazyn odtworzę z PV albo w najtańszym oknie zakupu",
                )
            )
        elif (
            profit_recharge_pending
            and profit_recharge_plan.get("charge_now", False)
        ):
            mode = "PROFIT_RECHARGE"
            reason = (
                f"Odtwarzam energię sprzedaną po wysokiej cenie; cel "
                f"{profit_recharge_plan.get('grid_charge_target_soc', profit_recharge_target_soc):.0f}% — "
                + str(profit_recharge_plan.get("reason", "wybrano najtańsze okno zakupu"))
            )
        elif (
            not grid_charge_blocked_by_pv
            and (
                cheap_grid_charge_plan.get("charge_now", False)
                or (
                    not cheap_grid_charge_plan.get("schedule_available", False)
                    and buy_price < economic_cheap_charge_price
                    and soc < charge_target_soc
                )
            )
        ):
            mode = "CHEAP_CHARGE"
            reason = str(cheap_grid_charge_plan.get("reason", "Tania energia — ładuję magazyn"))
        elif home_battery_protection_active:
            mode = "HOME_BATTERY_PRIORITY"
            reason = home_battery_protection_reason
        elif not battery_trade_enabled and sell_price >= economic_good_sell_price and soc > discharge_target_soc + 8:
            mode = "HOME_BATTERY_PRIORITY"
            reason = "Tryb handlu baterią jest wyłączony — nie sprzedaję energii z magazynu, bateria zostaje dla domu"
        elif pv_reality_lock and min_soc < soc < 90.0:
            mode = "PV_REALITY_HOLD"
            reason = str(pv_reality.get("reason", "PV realnie słabe — chronię magazyn"))
        elif pv_low_price_plan.get("charge_now", False):
            mode = "PV_LOW_PRICE_CHARGE"
            reason = str(pv_low_price_plan.get("reason", "Ładuję magazyn z PV w najgorszej godzinie sprzedaży"))
        elif pv_low_price_plan.get("export_now", False):
            mode = "PV_PRICE_EXPORT"
            reason = str(pv_low_price_plan.get("reason", "Przed najgorszymi godzinami sprzedaję PV i zachowuję miejsce w magazynie"))
        elif wait_for_better_sell:
            mode = "WAIT_BETTER_SELL_PRICE"
            if profit_mode_enabled:
                reason = str(profit_mode_plan.get("reason", "Czekam na najlepszą cenę sprzedaży"))
            else:
                reason = (
                    f"Zachowuję energię na lepszą sprzedaż: teraz {sell_price:.2f} PLN/kWh, "
                    f"najlepsza cena {best_sell_price:.2f} PLN/kWh o "
                    f"{sell_stats.get('best_sell_time_before_morning', '-')}"
                )
        elif sell_ready:
            mode = "SELL_BATTERY_HIGH_PRICE"
            if profit_mode_enabled:
                reason = str(profit_mode_plan.get("reason", "Sprzedaję energię z zyskiem"))
            else:
                reason = (
                    f"Sprzedaję teraz — cena {sell_price:.2f} PLN/kWh jest najlepsza "
                    "w chronionym oknie do następnego poranka"
                )
        elif (
            pv_low_price_plan.get("windows_completed", False)
            and soc >= charge_target_soc - 1.0
            and sell_price > max(0.0, economic_negative_sell_price)
            and pv_power > load_power + 50.0
        ):
            mode = "PV_PRICE_EXPORT"
            reason = (
                f"Godziny ładowania zakończone — sprzedaję bieżącą nadwyżkę PV "
                f"{max(0.0, pv_power - load_power):.0f} W nawet przy niskiej dodatniej cenie "
                f"{sell_price:.3f} PLN/kWh"
            )
        elif pv_power > 1000 and soc < charge_target_soc:
            mode = "PV_CHARGE"
            if pv_low_price_plan.get("windows_completed", False):
                reason = (
                    f"Godziny preferowanego ładowania zakończone, ale magazyn ma {soc:.0f}% "
                    f"przy celu {charge_target_soc:.0f}% — kontynuuję ładowanie z PV"
                )
            else:
                reason = "Produkcja PV ładuje magazyn"
        elif soc <= min_soc + 1.0 and pv_power < load_power + 250.0:
            mode = "MORNING_RESERVE_HOLD"
            reason = (
                f"Minimalny SOC osiągnięty — SOC {soc:.0f}%, "
                f"dolna granica magazynu {min_soc:.0f}%"
            )
        elif buy_price >= economic_expensive_buy_price and soc > self_use_reserve_soc + 1.0:
            mode = "EXPENSIVE_SELF_USE"
            reason = (
                f"Droga energia — używam baterii na dom do rezerwy "
                f"{self_use_reserve_soc:.0f}%"
            )
        else:
            mode = "NORMAL"
            reason = "Normalna praca systemu"

        huawei_ac = self._huawei_ac_plan(
            grid_connected=grid_connected, battery_voltage=battery_voltage,
            soc=soc, min_soc=min_soc, charge_target_soc=charge_target_soc, normal_mode=mode,
        )
        if huawei_ac["huawei_ac_status"] == "PLAN":
            huawei_ac["huawei_ac_fallback_mode"] = mode
            huawei_ac["huawei_ac_fallback_reason"] = reason
            mode = HUAWEI_AC_CHARGE
            reason = huawei_ac["huawei_ac_reason"]

        # HOMEON_MODE_HYSTERESIS_START
        mode_candidate = mode
        mode_min_hold_minutes = max(0.0, self._runtime_float("mode_min_hold_minutes", 10.0))
        mode_hysteresis_active = False
        mode_hold_remaining_minutes = 0.0
        mode_hysteresis_reason = "Brak blokady zmiany trybu"

        mode_priority = {
            "DISABLED": 100,
            "OFF_GRID": 99,
            "SAFE_MODE": 95,
            "BATTERY_VOLTAGE_HIGH": 94,
            "BATTERY_VOLTAGE_LOW": 93,
            "EMERGENCY_RESERVE": 90,
            "NEGATIVE_IMPORT": 85,
            "NEGATIVE_PRICE_EXPORT_BLOCK": 82,
            "PREPARE_NEGATIVE_PRICE_WINDOW": 80,
            "MONTHLY_FULL_CHARGE": 78,
            "MONTHLY_FULL_CHARGE_PV": 77,
            "HOME_BATTERY_PRIORITY": 75,
            "PV_REALITY_HOLD": 70,
            "SELL_BATTERY_HIGH_PRICE": 60,
            "WAIT_BETTER_SELL_PRICE": 55,
            "PV_PRICE_EXPORT": 54,
            "PV_LOW_PRICE_CHARGE": 53,
            "PROFIT_RECHARGE": 52,
            "CHEAP_CHARGE": 50,
            "MORNING_RESERVE_HOLD": 48,
            "EXPENSIVE_SELF_USE": 45,
            "PV_CHARGE": 35,
            "NORMAL": 10,
        }

        urgent_modes = {
            "DISABLED",
            "OFF_GRID",
            "SAFE_MODE",
            "BATTERY_VOLTAGE_HIGH",
            "BATTERY_VOLTAGE_LOW",
            "EMERGENCY_RESERVE",
            "NEGATIVE_IMPORT",
            "NEGATIVE_PRICE_EXPORT_BLOCK",
            "MONTHLY_FULL_CHARGE",
            "MONTHLY_FULL_CHARGE_PV",
            "HOME_BATTERY_PRIORITY",
            "SELL_BATTERY_HIGH_PRICE",
            "WAIT_BETTER_SELL_PRICE",
            "PROFIT_RECHARGE",
            "PV_PRICE_EXPORT",
            "PV_LOW_PRICE_CHARGE",
            HUAWEI_AC_CHARGE,
        }

        now_ts = dt_util.now().timestamp()
        last_mode = getattr(self, "_homeon_last_mode", None)
        last_mode_ts = float(getattr(self, "_homeon_last_mode_ts", 0.0) or 0.0)
        elapsed_minutes = (now_ts - last_mode_ts) / 60.0 if last_mode_ts > 0 else 9999.0

        if (
            last_mode
            and str(last_mode) != str(mode)
            and mode_min_hold_minutes > 0
            and elapsed_minutes < mode_min_hold_minutes
            and str(last_mode) not in urgent_modes
            and str(mode) not in urgent_modes
            and not (
                str(last_mode) == "MORNING_RESERVE_HOLD"
                and night_self_use_active
                and soc > min_soc + 1.0
            )
            and not (
                str(last_mode) == "CHEAP_CHARGE"
                and not cheap_grid_charge_plan.get("charge_now", False)
            )
            and not (
                str(last_mode) == "PROFIT_RECHARGE"
                and not profit_recharge_plan.get("charge_now", False)
            )
        ):
            last_priority = int(mode_priority.get(str(last_mode), 10))
            new_priority = int(mode_priority.get(str(mode), 10))

            if new_priority <= last_priority + 10:
                mode_hysteresis_active = True
                mode_hold_remaining_minutes = max(0.0, mode_min_hold_minutes - elapsed_minutes)
                mode_hysteresis_reason = (
                    f"Utrzymuję tryb {last_mode} jeszcze około {mode_hold_remaining_minutes:.1f} min. "
                    f"Nowy kandydat: {mode_candidate}. Powód kandydata: {reason}"
                )[:240]
                mode = str(last_mode)
                reason = mode_hysteresis_reason
            else:
                mode_hysteresis_reason = (
                    f"Zmiana z {last_mode} na {mode_candidate} dopuszczona, bo nowy tryb ma wyższy priorytet."
                )[:240]

        if str(getattr(self, "_homeon_last_mode", "")) != str(mode):
            self._homeon_last_mode = str(mode)
            self._homeon_last_mode_ts = now_ts
            self._homeon_last_mode_reason = str(reason)
        elif not getattr(self, "_homeon_last_mode_ts", None):
            self._homeon_last_mode_ts = now_ts
            self._homeon_last_mode_reason = str(reason)
        # HOMEON_MODE_HYSTERESIS_END
        # Selecting a balance source still does not activate the group writer.
        pro_grid = build_pro_grid_balance(
            source=self._conf_value(CONF_PRO_GRID_SOURCE, PRO_GRID_OFF),
            deye_import_positive=self._entity_id_list(self._conf_value(CONF_PRO_DEYE_IMPORT_POSITIVE)),
            deye_export_positive=self._entity_id_list(self._conf_value(CONF_PRO_DEYE_EXPORT_POSITIVE)),
            external_entity=self._conf_value(CONF_PRO_EXTERNAL_GRID_SENSOR, ""),
            external_import_positive=self._conf_bool(CONF_PRO_EXTERNAL_IMPORT_POSITIVE, True),
            coverage_confirmed=self._conf_bool(CONF_PRO_GRID_COVERAGE_CONFIRMED, False),
            read_power_w=self._fresh_power_w,
        )
        data = {
            **pro_grid,
            **huawei_ac,
            "enabled": enabled,
            "dry_run": dry_run,
            "mode": mode,
            "reason": reason,
            "mode_candidate": mode_candidate,
            "mode_hysteresis": "ON" if mode_hysteresis_active else "OFF",
            "mode_hysteresis_reason": mode_hysteresis_reason,
            "mode_hold_remaining_minutes": round(mode_hold_remaining_minutes, 1),
            "mode_min_hold_minutes": round(mode_min_hold_minutes, 1),

            "data_quality_status": data_quality_status,
            "data_quality_score": round(data_quality_score, 0),
            "data_quality_errors": " | ".join(data_quality_errors)[:240] if data_quality_errors else "Brak",
            "data_quality_warnings": " | ".join(data_quality_warnings)[:240] if data_quality_warnings else "Brak",
            "data_quality_last_ok": data_quality_last_ok,
            "safe_mode": "ON" if safe_mode_active else "OFF",
            "safe_mode_reason": safe_mode_reason,
            "safe_mode_action": safe_mode_action,

            "soc": round(soc, 1),
            "battery_power": round(battery_power, 0),
            "battery_status": battery_status,
            "battery_voltage": battery_voltage.get("voltage", 0.0),
            "battery_voltage_status": battery_voltage.get("status", "BRAK ENCJI"),
            "battery_voltage_reason": battery_voltage.get("reason", "-"),
            "battery_voltage_entity": battery_voltage.get("entity", "-"),
            "battery_voltage_source": battery_voltage.get("source", "-"),
            "battery_voltage_nominal": battery_voltage.get("nominal_voltage", 0.0),
            "battery_voltage_low_stop": battery_voltage.get("low_stop", 0.0),
            "battery_voltage_low_recovery": battery_voltage.get("low_recovery", 0.0),
            "battery_voltage_high_recovery": battery_voltage.get("high_recovery", 0.0),
            "battery_voltage_high_stop": battery_voltage.get("high_stop", 0.0),
            "battery_voltage_low_lock": "ON" if battery_voltage_low_lock else "OFF",
            "battery_voltage_high_lock": "ON" if battery_voltage_high_lock else "OFF",
            "battery_voltage_recovery_target_soc": round(
                min(100.0, max(soc + 10.0, emergency_soc + 10.0)),
                1,
            ),
            "pv_power": round(pv_power, 0),
            "load_power": round(load_power, 0),
            "installation_type": installation_type.upper(),
            "load_power_source": load_power_source,
            "inverter_load_power_raw": round(inverter_load_power_raw, 0),
            "ct_balanced_load_power": round(ct_balanced_load_power, 0),
            "grid_power": round(grid_power, 0),
            "grid_status": grid_status,
            "grid_connection_status": grid_connection_status,
            "grid_connection_source": grid_connection_source,
            "off_grid": "ON" if off_grid_active else "OFF",

            "buy_price": round(buy_price, 3),
            "sell_price": round(sell_price, 3),
            "buy_price_source_entity": buy_price_entities[0],
            "sell_price_source_entity": sell_price_entities[0],
            "pstryk_aio_price_schedule": "ON" if (
                buy_price_entities[0] in (DEFAULT_PSTRYK_BUY_PRICE_SENSOR, MODERN_PSTRYK_BUY_PRICE_SENSOR)
                and sell_price_entities[0] in (DEFAULT_PSTRYK_SELL_PRICE_SENSOR, MODERN_PSTRYK_SELL_PRICE_SENSOR)
            ) else "OFF",

            "economic_good_sell_price": round(economic_good_sell_price, 3),
            "economic_cheap_charge_price": round(economic_cheap_charge_price, 3),
            "economic_expensive_buy_price": round(economic_expensive_buy_price, 3),
            "economic_battery_cycle_cost": round(economic_battery_cycle_cost, 3),
            "economic_estimated_sell_profit": round(economic_estimated_sell_profit, 2),
            "economic_pv_export_opportunity": "ON" if pv_export_opportunity else "OFF",
            "economic_sell_ready": "ON" if sell_ready else "OFF",
            "economic_sell_reason": economic_sell_reason[:240],

            "cheap_charge_schedule_status": "AKTYWNE" if cheap_grid_charge_plan.get("charge_now", False) else "OCZEKIWANIE",
            "cheap_charge_windows": cheap_grid_charge_plan.get("windows", "brak"),
            "cheap_charge_required_hours": cheap_grid_charge_plan.get("required_hours", 0),
            "cheap_charge_missing_kwh": cheap_grid_charge_plan.get("missing_kwh", 0.0),
            "grid_savings_windows": ", ".join(
                f"{slot.start:%d.%m %H:%M} ({slot.buy_price:.3f} PLN/kWh)" for slot, _ in grid_savings_windows
            )[:240] or "brak",
            "grid_savings_planned_kwh": round(sum(kwh for _, kwh in grid_savings_windows), 2),
            "cheap_charge_estimated_power_kw": cheap_grid_charge_plan.get("estimated_charge_kw", 0.0),
            "cheap_charge_inverter_power_kw": cheap_grid_charge_plan.get("inverter_power_kw", 0.0),
            "cheap_charge_battery_c_rate": cheap_grid_charge_plan.get("battery_c_rate", 0.0),
            "cheap_charge_grid_target_soc": cheap_grid_charge_plan.get("grid_charge_target_soc", charge_target_soc),
            "cheap_charge_base_target_soc": round(cheap_charge_target_soc, 1),
            "cheap_charge_ready_by_hour": economic_charge_ready_by_hour,
            "cheap_charge_current_slot_kwh": cheap_grid_charge_plan.get("current_slot_charge_kwh", 0.0),
            "cheap_charge_bridge_only": "ON" if cheap_grid_charge_plan.get("bridge_charge_only", False) else "OFF",
            "cheap_charge_schedule_covers_deadline": "ON" if cheap_grid_charge_plan.get("schedule_covers_deadline", False) else "OFF",
            "cheap_charge_reason": str(cheap_grid_charge_plan.get("reason", "-"))[:240],
            "cheap_charge_predictive_floor_soc": cheap_grid_charge_plan.get("predictive_floor_soc", min_soc),
            "cheap_charge_predicted_depletion_by": cheap_grid_charge_plan.get("predicted_depletion_by", "-"),
            "cheap_charge_predicted_use_kwh": cheap_grid_charge_plan.get("predicted_use_before_charge_kwh", 0.0),
            "cheap_charge_predictive_precharge": "ON" if cheap_grid_charge_plan.get("predictive_precharge", False) else "OFF",
            "monthly_full_charge_status": str(monthly_full_charge.get("status", "WYŁĄCZONE")),
            "monthly_full_charge_reason": str(monthly_full_charge.get("reason", "-"))[:240],
            "monthly_full_charge_month": str(monthly_full_charge.get("month", "-")),
            "monthly_full_charge_windows": str(monthly_full_charge_plan.get("windows", "brak")),
            "monthly_full_charge_target_soc": 100.0,
            "monthly_full_charge_missing_kwh": round(monthly_missing_kwh, 2),
            "monthly_full_charge_completed_at": str(monthly_full_charge.get("completed_at", "-")),
            "grid_charge_blocked_by_pv": grid_charge_blocked_by_pv,
            "live_pv_surplus_for_charge_w": round(live_pv_surplus_for_charge_w, 0),
            "forecast_pv_surplus_for_charge_kwh": round(forecast_pv_surplus_for_charge_kwh, 2),

            "pv_forecast_today": round(pv_today, 1),
            "pv_forecast_tomorrow": round(pv_tomorrow, 1),
            "pv_forecast_status": pv_forecast_status,
            "pv_forecast_sources": pv_forecast_sources,
            "pv_forecast_tomorrow_control": round(pv_tomorrow_for_control, 1),
            "pv_forecast_control_factor": round(pv_forecast_factor, 3),

            "battery_capacity_kwh": round(battery_capacity_kwh, 1),
            "min_soc": round(min_soc, 1),
            "emergency_soc": round(emergency_soc, 1),
            "night_reserve_soc": round(night_reserve_soc, 1),
            "self_use_reserve_soc": round(self_use_reserve_soc, 1),
            "night_self_use_active": night_self_use_active,
            "morning_target_soc": round(morning_target_soc, 1),
            "charge_target_soc": round(charge_target_soc, 1),
            "discharge_target_soc": round(discharge_target_soc, 1),

            "target_source": target_source,
            "target_learning_weight": round(learning_weight * 100.0, 0),
            "target_expected_night_consumption_kwh": round(target_expected_night_consumption_kwh, 2),
            "target_expected_24h_consumption_kwh": round(target_expected_24h_consumption_kwh, 2),
            "target_pv_coverage_percent": round(target_pv_coverage_percent, 0),
            "target_required_reserve_kwh": round(target_required_reserve_kwh, 2),
            "target_reason": target_reason,

            "pv_reality_status": pv_reality.get("status", "—"),
            "pv_reality_score": pv_reality.get("score", 0),
            "pv_reality_expected_w": pv_reality.get("expected_w", 0),
            "pv_reality_lock": "ON" if pv_reality_lock else "OFF",
            "pv_reality_reason": pv_reality.get("reason", "—"),
            "pv_reality_installed_kwp": pv_reality.get("installed_kwp", 0),

            "available_to_sell_kwh": round(available_to_sell_kwh, 2),
            "battery_energy_kwh": round(battery_energy_kwh, 2),
            "free_space_kwh": round(free_space_kwh, 2),
            "energy_to_charge_target_kwh": round(energy_to_charge_target_kwh, 2),
            "energy_above_morning_target_kwh": round(energy_above_morning_target_kwh, 2),

            "deye_self_power": round(deye_self_power, 0),
            "battery_discharge_w": round(battery_discharge_w, 0),
            "battery_charge_w": round(battery_charge_w, 0),
            "grid_import_w": round(grid_import_w, 0),
            "grid_export_w": round(grid_export_w, 0),

            "battery_trade_enabled": "ON" if battery_trade_enabled else "OFF",
            "profit_mode_enabled": "ON" if profit_mode_enabled else "OFF",
            "profit_mode_status": str(profit_mode_plan.get("status", "WYŁĄCZONY")),
            "profit_mode_reason": str(profit_mode_plan.get("reason", "-")),
            "profit_mode_cheapest_buy_price": profit_mode_plan.get("cheapest_buy_price", 0.0),
            "profit_mode_best_sell_price": profit_mode_plan.get("best_sell_price", 0.0),
            "profit_mode_profit_per_kwh": profit_mode_plan.get("profit_per_kwh", 0.0),
            "profit_mode_sale_energy_kwh": profit_mode_plan.get("sale_energy_kwh", 0.0),
            "profit_mode_reserve_soc": profit_mode_plan.get("reserve_soc", 0.0),
            "profit_mode_expected_revenue": profit_mode_plan.get("expected_revenue", 0.0),
            "profit_mode_expected_purchase_cost": profit_mode_plan.get("expected_purchase_cost", 0.0),
            "profit_mode_expected_energy_cost": profit_mode_plan.get("expected_energy_cost", 0.0),
            "profit_mode_expected_cycle_cost": profit_mode_plan.get("expected_cycle_cost", 0.0),
            "profit_mode_expected_net_profit": profit_mode_plan.get("expected_net_profit", 0.0),
            "profit_mode_remaining_pv_kwh": profit_mode_plan.get("remaining_pv_kwh", 0.0),
            "profit_mode_remaining_home_consumption_kwh": profit_mode_plan.get(
                "remaining_home_consumption_kwh", 0.0
            ),
            "profit_mode_pv_refill_kwh": profit_mode_plan.get("pv_refill_kwh", 0.0),
            "profit_mode_grid_repurchase_kwh": profit_mode_plan.get("grid_repurchase_kwh", 0.0),
            "profit_mode_round_trip_efficiency": profit_mode_plan.get("round_trip_efficiency", 0.0),
            "stored_grid_charge_kwh": round(stored_grid_charge_kwh, 2),
            "stored_grid_charge_cost": round(stored_grid_charge_cost, 3),
            "stored_energy_sale_floor": round(stored_energy_sale_floor, 3),
            "profit_mode_forecast_refill_allowed": "ON" if profit_mode_plan.get("forecast_refill_allowed", False) else "OFF",
            "profit_mode_current_good_pv_sale": "ON" if profit_mode_plan.get("current_good_pv_sale", False) else "OFF",
            "profit_mode_current_good_grid_sale": "ON" if profit_mode_plan.get("current_good_grid_sale", False) else "OFF",
            "profit_mode_grid_refill_allowed": "ON" if profit_mode_plan.get("grid_refill_allowed", False) else "OFF",
            "profit_mode_max_repurchase_price": profit_mode_plan.get("max_profitable_repurchase_price", 0.0),
            "profit_mode_recharge_target_soc": profit_mode_plan.get("recharge_target_soc", 0.0),
            "profit_recharge_pending": "ON" if profit_recharge_pending else "OFF",
            "profit_recharge_windows": profit_recharge_plan.get("windows", "brak"),
            "profit_recharge_grid_target_soc": profit_recharge_plan.get(
                "grid_charge_target_soc",
                profit_recharge_target_soc,
            ),
            "profit_recharge_missing_kwh": profit_recharge_plan.get("missing_kwh", 0.0),
            "profit_recharge_reason": str(profit_recharge_plan.get("reason", "-"))[:240],
            "home_battery_protection": "ON" if home_battery_protection_active else "OFF",
            "home_battery_load_w": round(home_battery_load_w, 0),
            "home_battery_protection_reason": home_battery_protection_reason[:240],

            "negative_price_window_status": negative_price_plan.get("status", "BRAK"),
            "negative_price_window_start": negative_price_plan.get("start", "-"),
            "negative_price_window_end": negative_price_plan.get("end", "-"),
            "negative_price_min_buy_price": negative_price_plan.get("min_price", 0.0),
            "negative_price_energy_to_free_kwh": negative_price_plan.get("energy_to_free_kwh", 0.0),
            "negative_price_required_free_kwh": negative_price_plan.get("required_free_kwh", 0.0),
            "negative_price_target_soc_before": negative_price_plan.get("target_soc_before", 100.0),
            "negative_price_prepare_export_w": negative_price_plan.get("prepare_export_w", 0.0),
            "negative_price_strategy": negative_price_plan.get("strategy", "—"),
            "negative_price_reason": negative_price_plan.get("reason", "—"),

            "pv_price_strategy_status": pv_low_price_plan.get("status", "NIEAKTYWNE"),
            "pv_price_strategy_reason": pv_low_price_plan.get("reason", "—"),
            "pv_price_strategy_windows": pv_low_price_plan.get("windows", "—"),
            "pv_price_strategy_hours": pv_low_price_plan.get("hours_count", 0),
            "pv_price_strategy_windows_completed": bool(pv_low_price_plan.get("windows_completed", False)),
            "pv_price_strategy_target_soc": pv_low_price_plan.get("target_soc", 95.0),
            "pv_price_strategy_forecast_kwh": pv_low_price_plan.get("forecast_kwh", 0.0),
            "pv_price_strategy_remaining_forecast_kwh": pv_low_price_plan.get("remaining_forecast_kwh", 0.0),
            "pv_price_strategy_forecast_surplus_kwh": pv_low_price_plan.get("forecast_surplus_kwh", 0.0),
            "pv_price_strategy_missing_to_target_kwh": pv_low_price_plan.get("missing_to_target_kwh", 0.0),
            "pv_price_strategy_required_input_kwh": pv_low_price_plan.get("required_pv_input_kwh", 0.0),
            "pv_price_strategy_cheapest_price": pv_low_price_plan.get("cheapest_selected_price", 0.0),
            "pv_price_strategy_price_delta": pv_low_price_plan.get("price_delta", 0.0),
            "pv_price_strategy_surplus_w": pv_low_price_plan.get("pv_surplus_w", 0.0),
        }

        data.update(sell_stats)
        data = await update_learning(self, data)
        data = build_planner_data(self, data)
        data = await self._async_apply_site_control(data)
        event_mode = str(data.get("mode", "UNKNOWN"))
        event_confirmation = str(data.get("deye_command_confirmation", "UNKNOWN"))
        last_event_mode = str(getattr(self, "_homeon_last_event_mode", ""))
        last_event_confirmation = str(getattr(self, "_homeon_last_event_confirmation", ""))

        if event_mode != last_event_mode or event_confirmation != last_event_confirmation:
            self.hass.bus.async_fire(
                f"{DOMAIN}_decision",
                {
                    "entry_id": self.entry.entry_id,
                    "mode": event_mode,
                    "reason": str(data.get("reason", ""))[:240],
                    "soc": data.get("soc"),
                    "sell_price": data.get("sell_price"),
                    "next_action": data.get("plan_next_action"),
                    "next_action_time": data.get("plan_next_action_time"),
                    "deye_confirmation": event_confirmation,
                },
            )

        if event_mode != last_event_mode or event_confirmation != last_event_confirmation:
            self._homeon_last_event_mode = event_mode
            self._homeon_last_event_confirmation = event_confirmation
        return data
