from __future__ import annotations

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.helpers import selector

from .pro_grid import PRO_GRID_DEYE_SUM, PRO_GRID_EXTERNAL, PRO_GRID_OFF

from .const import (
    DOMAIN,
    CONF_SOC_SENSOR,
    CONF_BATTERY_POWER_SENSOR,
    CONF_BATTERY_VOLTAGE_SENSOR,
    CONF_PV_POWER_SENSOR,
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
    CONF_BUY_PRICE_SENSOR,
    CONF_SELL_PRICE_SENSOR,
    CONF_PV_FORECAST_TODAY_SENSOR,
    CONF_PV_FORECAST_TOMORROW_SENSOR,
    CONF_INSTALLATION_TYPE,
    CONF_PV_INSTALLED_KWP,
    CONF_HUAWEI_AC_ENABLED,
    CONF_HUAWEI_AC_POWER_SENSOR,
    CONF_HUAWEI_AC_GARAGE_RESERVE_W,
    CONF_HUAWEI_AC_MAX_CURRENT_A,
    CONF_HUAWEI_AC_GRID_METER_CONFIRMED,
    DEFAULT_HUAWEI_AC_POWER_SENSOR,
    DEFAULT_HUAWEI_AC_GARAGE_RESERVE_W,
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
    DEFAULT_PSTRYK_SELL_PRICE_SENSOR,
    DEFAULT_BATTERY_CAPACITY_KWH,
    DEFAULT_MIN_SOC,
    DEFAULT_EMERGENCY_SOC,
    DEFAULT_NIGHT_CONSUMPTION_KWH,
    DEFAULT_NIGHT_SAFETY_MARGIN,
    DEFAULT_MIN_NIGHT_RESERVE_SOC,
    DEFAULT_INVERTER_GRID_CHARGING_SWITCH,
    DEFAULT_INVERTER_EXPORT_SURPLUS_SWITCH,
    DEFAULT_INVERTER_MAX_CHARGE_CURRENT_NUMBER,
    DEFAULT_INVERTER_MAX_DISCHARGE_CURRENT_NUMBER,
    DEFAULT_INVERTER_WORK_MODE_SELECT,
    DEFAULT_INVERTER_WORK_MODE_SELL_OPTION,
    DEFAULT_INVERTER_WORK_MODE_PV_CHARGE_OPTION,
    DEFAULT_INSTALLATION_TYPE,
    DEFAULT_PV_INSTALLED_KWP,
    INSTALLATION_TYPE_CT,
    INSTALLATION_TYPE_LOAD,
)


SENSOR_SELECTOR = selector.EntitySelector(
    selector.EntitySelectorConfig(domain="sensor")
)

POWER_SENSORS_SELECTOR = selector.EntitySelector(
    selector.EntitySelectorConfig(domain="sensor", multiple=True)
)

PRO_GRID_SOURCE_SELECTOR = selector.SelectSelector(selector.SelectSelectorConfig(
    options=[PRO_GRID_OFF, PRO_GRID_DEYE_SUM, PRO_GRID_EXTERNAL],
    mode=selector.SelectSelectorMode.DROPDOWN,
    translation_key="pro_grid_source",
))

GRID_CONNECTION_SELECTOR = selector.EntitySelector(
    selector.EntitySelectorConfig(domain=["binary_sensor", "sensor"])
)

SWITCH_SELECTOR = selector.EntitySelector(
    selector.EntitySelectorConfig(domain="switch")
)

NUMBER_SELECTOR = selector.EntitySelector(
    selector.EntitySelectorConfig(domain="number")
)

SELECT_SELECTOR = selector.EntitySelector(
    selector.EntitySelectorConfig(domain="select")
)

EXPORT_CAP_SELECTOR = selector.EntitySelector(
    selector.EntitySelectorConfig(domain=["number", "sensor"])
)

BINARY_SENSOR_SELECTOR = selector.EntitySelector(
    selector.EntitySelectorConfig(domain="binary_sensor")
)

INSTALLATION_TYPE_SELECTOR = selector.SelectSelector(
    selector.SelectSelectorConfig(
        options=[
            selector.SelectOptionDict(value=INSTALLATION_TYPE_CT, label="CT — odbiorniki GRID mierzone przekładnikami"),
            selector.SelectOptionDict(value=INSTALLATION_TYPE_LOAD, label="LOAD — wszystkie odbiorniki za wyjściem LOAD"),
        ],
        mode=selector.SelectSelectorMode.DROPDOWN,
    )
)


def _schema(defaults: dict | None = None) -> vol.Schema:
    values = defaults or {}

    def value(key, default=None):
        return values.get(key, default)

    def optional_entity(key):
        configured = value(key)
        return vol.Optional(key, default=configured) if configured else vol.Optional(key)

    def required_entity(key, fallback=None):
        configured = value(key, fallback)
        return vol.Required(key, default=configured) if configured else vol.Required(key)

    return vol.Schema(
        {
            vol.Required(CONF_INSTALLATION_TYPE, default=value(CONF_INSTALLATION_TYPE, DEFAULT_INSTALLATION_TYPE)): INSTALLATION_TYPE_SELECTOR,
            required_entity(CONF_SOC_SENSOR): SENSOR_SELECTOR,
            required_entity(CONF_BATTERY_POWER_SENSOR): SENSOR_SELECTOR,
            optional_entity(CONF_BATTERY_VOLTAGE_SENSOR): SENSOR_SELECTOR,
            required_entity(CONF_PV_POWER_SENSOR): SENSOR_SELECTOR,
            vol.Required(CONF_HUAWEI_AC_ENABLED, default=value(CONF_HUAWEI_AC_ENABLED, False)): selector.BooleanSelector(),
            vol.Optional(CONF_HUAWEI_AC_POWER_SENSOR, description={
                "suggested_value": value(CONF_HUAWEI_AC_POWER_SENSOR, DEFAULT_HUAWEI_AC_POWER_SENSOR),
            }): SENSOR_SELECTOR,
            vol.Required(CONF_HUAWEI_AC_GARAGE_RESERVE_W, default=value(CONF_HUAWEI_AC_GARAGE_RESERVE_W, DEFAULT_HUAWEI_AC_GARAGE_RESERVE_W)): vol.All(vol.Coerce(float), vol.Range(min=0, max=20000)),
            vol.Required(CONF_HUAWEI_AC_MAX_CURRENT_A, default=value(CONF_HUAWEI_AC_MAX_CURRENT_A, 0.0)): vol.All(vol.Coerce(float), vol.Range(min=0, max=200)),
            vol.Required(CONF_HUAWEI_AC_GRID_METER_CONFIRMED, default=value(CONF_HUAWEI_AC_GRID_METER_CONFIRMED, False)): selector.BooleanSelector(),
            required_entity(CONF_LOAD_POWER_SENSOR): SENSOR_SELECTOR,
            required_entity(CONF_GRID_POWER_SENSOR): SENSOR_SELECTOR,
            vol.Required(CONF_PRO_GRID_SOURCE, default=value(CONF_PRO_GRID_SOURCE, PRO_GRID_OFF)): PRO_GRID_SOURCE_SELECTOR,
            vol.Optional(CONF_PRO_DEYE_IMPORT_POSITIVE, default=value(CONF_PRO_DEYE_IMPORT_POSITIVE, [])): POWER_SENSORS_SELECTOR,
            vol.Optional(CONF_PRO_DEYE_EXPORT_POSITIVE, default=value(CONF_PRO_DEYE_EXPORT_POSITIVE, [])): POWER_SENSORS_SELECTOR,
            optional_entity(CONF_PRO_EXTERNAL_GRID_SENSOR): SENSOR_SELECTOR,
            vol.Required(CONF_PRO_EXTERNAL_IMPORT_POSITIVE, default=value(CONF_PRO_EXTERNAL_IMPORT_POSITIVE, True)): selector.BooleanSelector(),
            vol.Required(CONF_PRO_GRID_COVERAGE_CONFIRMED, default=value(CONF_PRO_GRID_COVERAGE_CONFIRMED, False)): selector.BooleanSelector(),
            vol.Required(CONF_PRO_GROUP_ENABLED, default=value(CONF_PRO_GROUP_ENABLED, False)): selector.BooleanSelector(),
            vol.Required(CONF_PRO_GROUP_LIMIT_W, default=value(CONF_PRO_GROUP_LIMIT_W, 0)): vol.All(vol.Coerce(int), vol.Range(min=0, max=200_000)),
            vol.Required(CONF_PRO_GROUP_LIMITS_CONFIRMED, default=value(CONF_PRO_GROUP_LIMITS_CONFIRMED, False)): selector.BooleanSelector(),
            optional_entity(CONF_PRO_GROUP_FIRST_EXPORT_CAP): EXPORT_CAP_SELECTOR,
            optional_entity(CONF_PRO_GROUP_SECOND_EXPORT_CAP): EXPORT_CAP_SELECTOR,
            optional_entity(CONF_PRO_GROUP_SECOND_SOLAR_SELL): SWITCH_SELECTOR,
            optional_entity(CONF_PRO_GROUP_SECOND_WORK_MODE): SELECT_SELECTOR,
            optional_entity(CONF_PRO_GROUP_SECOND_GRID): BINARY_SENSOR_SELECTOR,
            optional_entity(CONF_GRID_CONNECTION_SENSOR): GRID_CONNECTION_SELECTOR,
            required_entity(CONF_BUY_PRICE_SENSOR, DEFAULT_PSTRYK_BUY_PRICE_SENSOR): SENSOR_SELECTOR,
            required_entity(CONF_SELL_PRICE_SENSOR, DEFAULT_PSTRYK_SELL_PRICE_SENSOR): SENSOR_SELECTOR,
            optional_entity(CONF_PV_FORECAST_TODAY_SENSOR): SENSOR_SELECTOR,
            optional_entity(CONF_PV_FORECAST_TOMORROW_SENSOR): SENSOR_SELECTOR,
            vol.Required(CONF_PV_INSTALLED_KWP, default=value(CONF_PV_INSTALLED_KWP, DEFAULT_PV_INSTALLED_KWP)): vol.Coerce(float),
            vol.Required(CONF_BATTERY_CAPACITY_KWH, default=value(CONF_BATTERY_CAPACITY_KWH, DEFAULT_BATTERY_CAPACITY_KWH)): vol.Coerce(float),
            vol.Required(CONF_MIN_SOC, default=value(CONF_MIN_SOC, DEFAULT_MIN_SOC)): vol.Coerce(float),
            vol.Required(CONF_EMERGENCY_SOC, default=value(CONF_EMERGENCY_SOC, DEFAULT_EMERGENCY_SOC)): vol.Coerce(float),
            vol.Required(CONF_NIGHT_CONSUMPTION_KWH, default=value(CONF_NIGHT_CONSUMPTION_KWH, DEFAULT_NIGHT_CONSUMPTION_KWH)): vol.Coerce(float),
            vol.Required(CONF_NIGHT_SAFETY_MARGIN, default=value(CONF_NIGHT_SAFETY_MARGIN, DEFAULT_NIGHT_SAFETY_MARGIN)): vol.Coerce(float),
            vol.Required(CONF_MIN_NIGHT_RESERVE_SOC, default=value(CONF_MIN_NIGHT_RESERVE_SOC, DEFAULT_MIN_NIGHT_RESERVE_SOC)): vol.Coerce(float),
            vol.Required(CONF_BATTERY_DISCHARGE_POSITIVE, default=value(CONF_BATTERY_DISCHARGE_POSITIVE, True)): selector.BooleanSelector(),
            vol.Required(CONF_GRID_IMPORT_POSITIVE, default=value(CONF_GRID_IMPORT_POSITIVE, True)): selector.BooleanSelector(),
            vol.Required(CONF_INVERTER_GRID_CHARGING_SWITCH, default=value(CONF_INVERTER_GRID_CHARGING_SWITCH, DEFAULT_INVERTER_GRID_CHARGING_SWITCH)): SWITCH_SELECTOR,
            vol.Required(CONF_INVERTER_EXPORT_SURPLUS_SWITCH, default=value(CONF_INVERTER_EXPORT_SURPLUS_SWITCH, DEFAULT_INVERTER_EXPORT_SURPLUS_SWITCH)): SWITCH_SELECTOR,
            vol.Required(CONF_INVERTER_MAX_CHARGE_CURRENT_NUMBER, default=value(CONF_INVERTER_MAX_CHARGE_CURRENT_NUMBER, DEFAULT_INVERTER_MAX_CHARGE_CURRENT_NUMBER)): NUMBER_SELECTOR,
            vol.Required(CONF_INVERTER_MAX_DISCHARGE_CURRENT_NUMBER, default=value(CONF_INVERTER_MAX_DISCHARGE_CURRENT_NUMBER, DEFAULT_INVERTER_MAX_DISCHARGE_CURRENT_NUMBER)): NUMBER_SELECTOR,
            vol.Required(CONF_INVERTER_WORK_MODE_SELECT, default=value(CONF_INVERTER_WORK_MODE_SELECT, DEFAULT_INVERTER_WORK_MODE_SELECT)): SELECT_SELECTOR,
            vol.Required(CONF_INVERTER_WORK_MODE_SELL_OPTION, default=value(CONF_INVERTER_WORK_MODE_SELL_OPTION, DEFAULT_INVERTER_WORK_MODE_SELL_OPTION)): str,
            vol.Required(CONF_INVERTER_WORK_MODE_PV_CHARGE_OPTION, default=value(CONF_INVERTER_WORK_MODE_PV_CHARGE_OPTION, DEFAULT_INVERTER_WORK_MODE_PV_CHARGE_OPTION)): str,
        }
    )


class HomeOnEnergyManagerConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}

        if user_input is not None:
            await self.async_set_unique_id("homeon_energy_manager_default")
            self._abort_if_unique_id_configured()

            return self.async_create_entry(
                title="HomeOn Energy Manager",
                data=user_input,
            )

        return self.async_show_form(
            step_id="user",
            data_schema=_schema(),
            errors=errors,
        )

    @staticmethod
    def async_get_options_flow(config_entry):
        return HomeOnEnergyManagerOptionsFlow(config_entry)


class HomeOnEnergyManagerOptionsFlow(config_entries.OptionsFlow):
    def __init__(self, config_entry):
        self._config_entry = config_entry

    async def async_step_init(self, user_input=None):
        if user_input is not None:
            updated = dict(self._config_entry.options)
            updated.update(user_input)
            return self.async_create_entry(title="", data=updated)

        current = dict(self._config_entry.data)
        current.update(self._config_entry.options)
        return self.async_show_form(step_id="init", data_schema=_schema(current))
