DOMAIN = "homeon_energy_manager"

CONF_SOC_SENSOR = "soc_sensor"
CONF_BATTERY_POWER_SENSOR = "battery_power_sensor"
CONF_BATTERY_VOLTAGE_SENSOR = "battery_voltage_sensor"
CONF_PV_POWER_SENSOR = "pv_power_sensor"
CONF_LOAD_POWER_SENSOR = "load_power_sensor"
CONF_GRID_POWER_SENSOR = "grid_power_sensor"
CONF_GRID_CONNECTION_SENSOR = "grid_connection_sensor"
CONF_BUY_PRICE_SENSOR = "buy_price_sensor"
CONF_SELL_PRICE_SENSOR = "sell_price_sensor"
CONF_PV_FORECAST_TODAY_SENSOR = "pv_forecast_today_sensor"
CONF_PV_FORECAST_TOMORROW_SENSOR = "pv_forecast_tomorrow_sensor"
CONF_INSTALLATION_TYPE = "installation_type"
CONF_PV_INSTALLED_KWP = "pv_installed_kwp"

CONF_PRO_GRID_SOURCE = "pro_grid_source"
CONF_PRO_DEYE_IMPORT_POSITIVE = "pro_deye_import_positive"
CONF_PRO_DEYE_EXPORT_POSITIVE = "pro_deye_export_positive"
CONF_PRO_EXTERNAL_GRID_SENSOR = "pro_external_grid_sensor"
CONF_PRO_EXTERNAL_IMPORT_POSITIVE = "pro_external_import_positive"
CONF_PRO_GRID_COVERAGE_CONFIRMED = "pro_grid_coverage_confirmed"
CONF_PRO_GROUP_ENABLED = "pro_group_enabled"
CONF_PRO_GROUP_LIMIT_W = "pro_group_limit_w"
CONF_PRO_GROUP_LIMITS_CONFIRMED = "pro_group_limits_confirmed"
CONF_PRO_GROUP_FIRST_EXPORT_CAP = "pro_group_first_export_cap"
CONF_PRO_GROUP_SECOND_EXPORT_CAP = "pro_group_second_export_cap"
CONF_PRO_GROUP_SECOND_SOLAR_SELL = "pro_group_second_solar_sell"
CONF_PRO_GROUP_SECOND_WORK_MODE = "pro_group_second_work_mode"
CONF_PRO_GROUP_SECOND_GRID = "pro_group_second_grid"

CONF_HUAWEI_AC_ENABLED = "huawei_ac_enabled"
CONF_HUAWEI_AC_POWER_SENSOR = "huawei_ac_power_sensor"
CONF_HUAWEI_AC_GARAGE_RESERVE_W = "huawei_ac_garage_reserve_w"
CONF_HUAWEI_AC_MAX_CURRENT_A = "huawei_ac_max_current_a"
CONF_HUAWEI_AC_GRID_METER_CONFIRMED = "huawei_ac_grid_meter_confirmed"
DEFAULT_HUAWEI_AC_POWER_SENSOR = "sensor.inwerter_moc_czynna"
DEFAULT_HUAWEI_AC_GARAGE_RESERVE_W = 100.0
HUAWEI_AC_CHARGE = "HUAWEI_AC_CHARGE"

INSTALLATION_TYPE_CT = "ct"
INSTALLATION_TYPE_LOAD = "load"
DEFAULT_INSTALLATION_TYPE = INSTALLATION_TYPE_CT
DEFAULT_PV_INSTALLED_KWP = 0.0

CONF_BATTERY_CAPACITY_KWH = "battery_capacity_kwh"
CONF_MIN_SOC = "min_soc"
CONF_EMERGENCY_SOC = "emergency_soc"
CONF_NIGHT_CONSUMPTION_KWH = "night_consumption_kwh"
CONF_NIGHT_SAFETY_MARGIN = "night_safety_margin"
CONF_MIN_NIGHT_RESERVE_SOC = "min_night_reserve_soc"

CONF_BATTERY_DISCHARGE_POSITIVE = "battery_discharge_positive"
CONF_GRID_IMPORT_POSITIVE = "grid_import_positive"


CONF_INVERTER_GRID_CHARGING_SWITCH = "inverter_grid_charging_switch"
CONF_INVERTER_EXPORT_SURPLUS_SWITCH = "inverter_export_surplus_switch"
CONF_INVERTER_MAX_CHARGE_CURRENT_NUMBER = "inverter_max_charge_current_number"
CONF_INVERTER_MAX_DISCHARGE_CURRENT_NUMBER = "inverter_max_discharge_current_number"
CONF_INVERTER_WORK_MODE_SELECT = "inverter_work_mode_select"
CONF_INVERTER_WORK_MODE_SELL_OPTION = "inverter_work_mode_sell_option"
CONF_INVERTER_WORK_MODE_PV_CHARGE_OPTION = "inverter_work_mode_pv_charge_option"

DEFAULT_PSTRYK_BUY_PRICE_SENSOR = "sensor.pstryk_aio_obecna_cena_zakupu_pradu"
DEFAULT_PSTRYK_BUY_PRICE_TOMORROW_SENSOR = "sensor.pstryk_aio_cena_zakupu_pradu_jutro"
DEFAULT_PSTRYK_SELL_PRICE_SENSOR = "sensor.pstryk_aio_obecna_cena_sprzedazy_pradu"
DEFAULT_PSTRYK_SELL_PRICE_TOMORROW_SENSOR = "sensor.pstryk_aio_cena_sprzedazy_pradu_jutro"
MODERN_PSTRYK_BUY_PRICE_SENSOR = "sensor.pstryk_current_buy_price"
MODERN_PSTRYK_SELL_PRICE_SENSOR = "sensor.pstryk_current_sell_price"
MODERN_PSTRYK_BUY_PRICE_SCHEDULE_SENSOR = "sensor.pstryk_json_buy"
MODERN_PSTRYK_SELL_PRICE_SCHEDULE_SENSOR = "sensor.pstryk_json_sell"

DEFAULT_BATTERY_CAPACITY_KWH = 30.0
DEFAULT_MIN_SOC = 15.0
DEFAULT_EMERGENCY_SOC = 10.0
DEFAULT_NIGHT_CONSUMPTION_KWH = 10.0
DEFAULT_NIGHT_SAFETY_MARGIN = 1.25
DEFAULT_MIN_NIGHT_RESERVE_SOC = 30.0


DEFAULT_INVERTER_GRID_CHARGING_SWITCH = "switch.inverter_battery_grid_charging"
DEFAULT_INVERTER_EXPORT_SURPLUS_SWITCH = "switch.inverter_export_surplus"
DEFAULT_INVERTER_MAX_CHARGE_CURRENT_NUMBER = "number.inverter_battery_max_charging_current"
DEFAULT_INVERTER_MAX_DISCHARGE_CURRENT_NUMBER = "number.inverter_battery_max_discharging_current"
DEFAULT_INVERTER_WORK_MODE_SELECT = "select.inverter_work_mode"
DEFAULT_INVERTER_WORK_MODE_SELL_OPTION = "Export First"
DEFAULT_INVERTER_WORK_MODE_PV_CHARGE_OPTION = "Zero Export To CT"
DEFAULT_INVERTER_WORK_MODE_LOAD_OPTION = "Zero Export To Load"
