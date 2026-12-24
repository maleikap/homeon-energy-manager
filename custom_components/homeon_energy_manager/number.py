from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfEnergy, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CONF_PV_INSTALLED_KWP,
    DEFAULT_BATTERY_CAPACITY_KWH,
    DEFAULT_PV_INSTALLED_KWP,
    DOMAIN,
)


NUMBERS = [
    (
        "battery_capacity_kwh",
        "Pojemność magazynu",
        1,
        500,
        0.1,
        UnitOfEnergy.KILO_WATT_HOUR,
        "mdi:battery-high",
        DEFAULT_BATTERY_CAPACITY_KWH,
    ),
    (
        "inverter_export_target_w",
        "Maksymalny eksport",
        0,
        24000,
        100,
        UnitOfPower.WATT,
        "mdi:transmission-tower-export",
        10000,
    ),
    (
        "inverter_rated_power_kw",
        "Moc znamionowa falownika",
        0.5,
        1000,
        0.5,
        "kW",
        "mdi:solar-power-variant",
        20,
    ),
    (
        "battery_max_charge_c_rate",
        "Maksymalny C-rate ładowania baterii",
        0.05,
        2,
        0.05,
        "C",
        "mdi:battery-clock",
        0.5,
    ),
    (
        "inverter_charge_current_a",
        "Prąd ładowania",
        0,
        200,
        1,
        "A",
        "mdi:battery-arrow-up",
        80,
    ),
    (
        "grid_charge_planning_power_kw",
        "Limit mocy planowania ładowania z sieci (0 = auto)",
        0,
        1000,
        0.1,
        "kW",
        "mdi:battery-clock",
        0,
    ),
    (
        "inverter_discharge_current_a",
        "Prąd rozładowania",
        0,
        200,
        1,
        "A",
        "mdi:battery-arrow-down",
        120,
    ),
    (
        "inverter_safe_discharge_current_a",
        "Bezpieczny prąd rozładowania",
        0,
        200,
        1,
        "A",
        "mdi:battery-lock",
        20,
    ),
    (
        CONF_PV_INSTALLED_KWP,
        "Moc instalacji PV kWp",
        DEFAULT_PV_INSTALLED_KWP,
        200,
        0.1,
        "kWp",
        "mdi:solar-power-variant",
        0,
    ),
    ("economic_good_sell_price", "Cena dobrej sprzedaży", -5, 5, 0.01, "PLN/kWh", "mdi:cash-plus", 0.55),
    ("economic_cheap_charge_price", "Cena taniego ładowania", -5, 5, 0.01, "PLN/kWh", "mdi:battery-plus", 0.30),
    ("economic_negative_buy_price", "Próg ceny ujemnej zakupu", -5, 5, 0.01, "PLN/kWh", "mdi:cash-minus", 0.00),
    ("economic_negative_sell_price", "Próg ceny ujemnej sprzedaży", -5, 5, 0.01, "PLN/kWh", "mdi:cash-remove", 0.00),
    ("economic_expensive_buy_price", "Cena drogiego zakupu", -5, 5, 0.01, "PLN/kWh", "mdi:cash-alert", 0.55),
    ("economic_min_sell_price_prepare", "Minimalna cena zwalniania magazynu", -5, 5, 0.01, "PLN/kWh", "mdi:battery-arrow-down", 0.05),
    ("economic_min_energy_to_free_kwh", "Minimalna energia do zwolnienia", 0, 100, 0.1, "kWh", "mdi:battery-minus", 0.5),
    ("economic_negative_prepare_hours", "Maksymalny czas przygotowania ceny ujemnej", 0, 24, 0.5, "h", "mdi:clock-fast", 6),
    ("economic_max_soc_after_negative_charge", "Maksymalny SOC po cenie ujemnej", 50, 100, 1, "%", "mdi:battery-check", 100),
    ("economic_battery_cycle_cost", "Koszt cyklu baterii", 0, 5, 0.01, "PLN/kWh", "mdi:battery-sync", 0.15),
    ("economic_min_arbitrage_profit", "Minimalny zysk arbitrażu", 0, 200, 0.1, "PLN", "mdi:cash-check", 1.0),
    ("battery_charge_efficiency_percent", "Sprawność ładowania baterii", 50, 100, 0.5, "%", "mdi:battery-plus", 94),
    ("battery_discharge_efficiency_percent", "Sprawność rozładowania baterii", 50, 100, 0.5, "%", "mdi:battery-minus", 94),
    ("battery_nominal_voltage_v", "Napięcie nominalne baterii", 12, 1000, 0.1, "V", "mdi:sine-wave", 51.2),
    ("battery_low_voltage_stop_v", "Napięcie ochrony przed rozładowaniem", 0, 1000, 0.1, "V", "mdi:battery-alert", 0),
    ("battery_low_voltage_recovery_v", "Napięcie powrotu po niskim napięciu", 0, 1000, 0.1, "V", "mdi:battery-check", 0),
    ("battery_high_voltage_recovery_v", "Napięcie powrotu po wysokim napięciu", 0, 1000, 0.1, "V", "mdi:battery-check-outline", 0),
    ("battery_high_voltage_stop_v", "Napięcie ochrony przed przeładowaniem", 0, 1000, 0.1, "V", "mdi:battery-alert-variant", 0),
    ("mode_min_hold_minutes", "Minimalny czas trybu EMS", 0, 60, 1, "min", "mdi:timer-lock", 10),
    ("deye_min_command_interval_seconds", "Minimalny odstęp komend Deye", 0, 1800, 5, "s", "mdi:timer-cog", 120),
    ("deye_max_changes_per_run", "Maksymalna liczba zmian Deye", 1, 10, 1, "zmian", "mdi:shield-counter", 6),
]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]

    async_add_entities(
        HomeOnNumber(coordinator, entry, key, name, min_v, max_v, step, unit, icon, default)
        for key, name, min_v, max_v, step, unit, icon, default in NUMBERS
    )


class HomeOnNumber(CoordinatorEntity, NumberEntity):
    def __init__(
        self,
        coordinator,
        entry,
        key,
        name,
        min_v,
        max_v,
        step,
        unit,
        icon,
        default,
    ):
        super().__init__(coordinator)
        self._entry = entry
        self._key = key
        self._default = float(default)

        self._attr_name = f"HomeOn {name}"
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_native_min_value = float(min_v)
        self._attr_native_max_value = float(max_v)
        self._attr_native_step = float(step)
        self._attr_native_unit_of_measurement = unit
        self._attr_icon = icon
        self._attr_mode = NumberMode.BOX
        self._attr_entity_category = EntityCategory.CONFIG
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": "HomeOn Energy Manager",
            "manufacturer": "HomeOn",
            "model": "Energy Manager",
            "sw_version": "1.2.63",
        }

    @property
    def native_value(self):
        value = self.hass.data[DOMAIN][self._entry.entry_id].get(
            self._key,
            self._entry.options.get(
                self._key,
                self._entry.data.get(self._key, self._default),
            ),
        )

        try:
            return float(value)
        except Exception:
            return self._default

    async def async_set_native_value(self, value: float) -> None:
        final_value = float(value)

        final_value = max(final_value, float(self.native_min_value))
        final_value = min(final_value, float(self.native_max_value))

        self.hass.data[DOMAIN][self._entry.entry_id][self._key] = final_value

        options = dict(self._entry.options)
        options[self._key] = final_value
        self.hass.config_entries.async_update_entry(self._entry, options=options)

        self.async_write_ha_state()
        await self.coordinator.async_request_refresh()
