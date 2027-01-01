from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfEnergy, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN

PERCENT = "%"
MAX_STATE_LENGTH = 255

MAIN_SENSOR_KEYS = {
    "mode",
    "reason",
    "soc",
    "battery_status",
    "battery_power",
    "battery_voltage",
    "battery_voltage_status",
    "pv_power",
    "load_power",
    "grid_power",
    "grid_status",
    "grid_connection_status",
    "off_grid",
    "grid_import_w",
    "grid_export_w",
    "buy_price",
    "sell_price",
    "pv_forecast_today",
    "pv_forecast_tomorrow",
    "charge_target_soc",
    "discharge_target_soc",
    "self_use_reserve_soc",
    "plan_next_action",
    "plan_next_action_time",
    "safe_mode",
}


SENSORS = [
    # Podstawowe decyzje EMS
    ("mode", "Tryb EMS", None, "mdi:state-machine"),
    ("reason", "Decyzja EMS", None, "mdi:text-box-check"),

    # Energia teraz
    ("soc", "SOC magazynu", PERCENT, "mdi:battery"),
    ("battery_status", "Status baterii", None, "mdi:battery-sync"),
    ("battery_power", "Moc baterii", UnitOfPower.WATT, "mdi:battery-charging"),
    ("battery_voltage", "Napięcie baterii", "V", "mdi:sine-wave"),
    ("battery_voltage_status", "Ochrona napięciowa baterii", None, "mdi:battery-heart-variant"),
    ("battery_voltage_reason", "Decyzja ochrony napięciowej", None, "mdi:text-box-check"),
    ("battery_voltage_entity", "Encja napięcia baterii", None, "mdi:source-branch"),
    ("battery_voltage_source", "Źródło napięcia baterii", None, "mdi:database-eye"),
    ("battery_voltage_nominal", "Napięcie nominalne baterii", "V", "mdi:battery"),
    ("battery_voltage_low_stop", "Próg niskiego napięcia STOP", "V", "mdi:battery-alert"),
    ("battery_voltage_low_recovery", "Próg powrotu po niskim napięciu", "V", "mdi:battery-check"),
    ("battery_voltage_high_recovery", "Próg powrotu po wysokim napięciu", "V", "mdi:battery-check-outline"),
    ("battery_voltage_high_stop", "Próg wysokiego napięcia STOP", "V", "mdi:battery-alert-variant"),
    ("battery_voltage_low_lock", "Blokada niskiego napięcia", None, "mdi:battery-lock"),
    ("battery_voltage_high_lock", "Blokada wysokiego napięcia", None, "mdi:battery-lock"),
    ("battery_voltage_recovery_target_soc", "Cel SOC odbudowy napięcia", PERCENT, "mdi:battery-plus"),
    ("inverter_tou_active_slot", "Aktywny program Time of Use", None, "mdi:clock-check-outline"),
    ("inverter_tou_active_start", "Początek aktywnego programu Time of Use", None, "mdi:clock-start"),
    ("inverter_tou_profile", "Profil encji Time of Use", None, "mdi:database-cog-outline"),
    ("inverter_tou_time_entity", "Encja godziny programu Time of Use", None, "mdi:clock-outline"),
    ("inverter_tou_charging_entity", "Encja ładowania programu Time of Use", None, "mdi:battery-clock"),
    ("inverter_tou_soc_entity", "Encja SOC programu Time of Use", None, "mdi:battery-cog-outline"),
    ("inverter_tou_current_soc", "Aktualny SOC programu Time of Use", PERCENT, "mdi:battery-clock-outline"),
    ("inverter_tou_target_soc", "Cel SOC programu Time of Use", PERCENT, "mdi:battery-clock-outline"),
    ("inverter_tou_use_timer_entity", "Encja Use Timer", None, "mdi:timer-cog-outline"),
    ("inverter_tou_use_timer_state", "Stan Use Timer", None, "mdi:timer-check-outline"),
    ("inverter_tou_control_status", "Sterowanie Time of Use", None, "mdi:calendar-sync"),
    ("battery_discharge_w", "Rozładowanie baterii", UnitOfPower.WATT, "mdi:battery-arrow-down"),
    ("battery_charge_w", "Ładowanie baterii", UnitOfPower.WATT, "mdi:battery-arrow-up"),
    ("pv_power", "Moc PV", UnitOfPower.WATT, "mdi:solar-power"),
    ("load_power", "Moc domu", UnitOfPower.WATT, "mdi:home-lightning-bolt"),
    ("installation_type", "Typ instalacji", None, "mdi:home-switch"),
    ("load_power_source", "Źródło mocy domu", None, "mdi:source-branch"),
    ("inverter_load_power_raw", "Surowa moc LOAD", UnitOfPower.WATT, "mdi:home-lightning-bolt-outline"),
    ("ct_balanced_load_power", "Moc domu z bilansu CT", UnitOfPower.WATT, "mdi:current-ac"),
    ("grid_power", "Moc sieci", UnitOfPower.WATT, "mdi:transmission-tower"),
    ("grid_status", "Status sieci", None, "mdi:transmission-tower-import"),
    ("grid_connection_status", "Stan połączenia z siecią", None, "mdi:transmission-tower"),
    ("grid_connection_source", "Źródło stanu sieci", None, "mdi:source-branch"),
    ("off_grid", "OFF-GRID", None, "mdi:transmission-tower-off"),
    ("grid_import_w", "Import z sieci", UnitOfPower.WATT, "mdi:transmission-tower-import"),
    ("grid_export_w", "Eksport do sieci", UnitOfPower.WATT, "mdi:transmission-tower-export"),
    ("pro_grid_status", "Pro — status bilansu przyłącza", None, "mdi:meter-electric"),
    ("pro_grid_reason", "Pro — opis bilansu przyłącza", None, "mdi:text-box-check"),
    ("pro_grid_net_w", "Pro — moc netto przyłącza", UnitOfPower.WATT, "mdi:transmission-tower"),
    ("pro_grid_import_w", "Pro — import przyłącza", UnitOfPower.WATT, "mdi:transmission-tower-import"),
    ("pro_grid_export_w", "Pro — eksport przyłącza", UnitOfPower.WATT, "mdi:transmission-tower-export"),
    ("pro_group_status", "Pro — status wspólnego sterowania", None, "mdi:solar-power-variant"),
    ("pro_group_reason", "Pro — decyzja wspólnego sterowania", None, "mdi:text-box-check"),
    ("pro_group_limit_w", "Pro — limit eksportu przyłącza", UnitOfPower.WATT, "mdi:transmission-tower-export"),
    ("pro_group_budget_w", "Pro — suma dopuszczonych limitów Deye", UnitOfPower.WATT, "mdi:lightning-bolt"),
    ("huawei_ac_power_w", "Huawei AC — moc produkcji", UnitOfPower.WATT, "mdi:solar-power"),
    ("huawei_ac_surplus_w", "Huawei AC — szacowana nadwyżka", UnitOfPower.WATT, "mdi:solar-power"),
    ("huawei_ac_target_current_a", "Huawei AC — zadany limit prądu", "A", "mdi:current-dc"),
    ("huawei_ac_import_w", "Huawei AC — zmierzony import przyłącza", UnitOfPower.WATT, "mdi:transmission-tower-import"),
    ("huawei_ac_export_w", "Huawei AC — zmierzony eksport przyłącza", UnitOfPower.WATT, "mdi:transmission-tower-export"),
    ("huawei_ac_meter_status", "Huawei AC — wiarygodność pomiaru sieci", None, "mdi:meter-electric"),
    ("huawei_ac_status", "Huawei AC — status", None, "mdi:battery-clock"),
    ("huawei_ac_reason", "Huawei AC — decyzja lub powód wstrzymania", None, "mdi:text-box-check"),
    ("deye_self_power", "Pobór własny falownika", UnitOfPower.WATT, "mdi:power-plug"),

    # Ceny i prognoza
    ("buy_price", "Cena zakupu", "PLN/kWh", "mdi:cash-plus"),
    ("sell_price", "Cena sprzedaży", "PLN/kWh", "mdi:cash-minus"),
    ("sell_price_sensor_state", "Cena sprzedaży — stan encji", "PLN/kWh", "mdi:database-clock"),
    ("sell_price_source", "Źródło ceny sprzedaży", None, "mdi:source-branch"),
    ("best_sell_price_24h", "Najlepsza cena sprzedaży 24h", "PLN/kWh", "mdi:cash-clock"),
    ("best_sell_time_24h", "Godzina najlepszej sprzedaży", None, "mdi:clock-star-four-points"),
    ("next_better_sell_price", "Następna lepsza cena sprzedaży", "PLN/kWh", "mdi:cash-clock"),
    ("next_better_sell_time", "Godzina następnej lepszej sprzedaży", None, "mdi:clock-fast"),
    ("pv_forecast_today", "Prognoza PV dziś", UnitOfEnergy.KILO_WATT_HOUR, "mdi:weather-sunny"),
    ("pv_forecast_tomorrow", "Prognoza PV jutro", UnitOfEnergy.KILO_WATT_HOUR, "mdi:weather-sunny-alert"),
    ("pv_forecast_status", "Status źródła prognozy PV", None, "mdi:weather-partly-cloudy"),
    ("pv_forecast_tomorrow_control", "Prognoza PV jutro użyta przez EMS", UnitOfEnergy.KILO_WATT_HOUR, "mdi:weather-partly-cloudy"),
    ("pv_forecast_control_factor", "Korekta prognozy PV EMS", None, "mdi:tune-variant"),
    ("pv_price_strategy_status", "Strategia cenowa PV", None, "mdi:solar-power-variant"),
    ("pv_price_strategy_reason", "Powód strategii cenowej PV", None, "mdi:text-box-check"),
    ("pv_price_strategy_windows", "Najgorsze godziny sprzedaży PV", None, "mdi:clock-alert"),
    ("pv_price_strategy_hours", "Liczba godzin ładowania PV", None, "mdi:clock-outline"),
    ("pv_price_strategy_target_soc", "Cel SOC strategii PV", PERCENT, "mdi:battery-charging"),
    ("pv_price_strategy_forecast_kwh", "Prognoza strategii PV", UnitOfEnergy.KILO_WATT_HOUR, "mdi:weather-sunny"),
    ("pv_price_strategy_remaining_forecast_kwh", "Pozostała prognoza strategii PV", UnitOfEnergy.KILO_WATT_HOUR, "mdi:weather-sunny-clock"),
    ("pv_price_strategy_forecast_surplus_kwh", "Prognozowana nadwyżka do ładowania PV", UnitOfEnergy.KILO_WATT_HOUR, "mdi:solar-power-variant"),
    ("pv_price_strategy_missing_to_target_kwh", "Brakująca energia do celu PV", UnitOfEnergy.KILO_WATT_HOUR, "mdi:battery-plus"),
    ("pv_price_strategy_required_input_kwh", "Wymagane ładowanie PV do celu", UnitOfEnergy.KILO_WATT_HOUR, "mdi:battery-charging-medium"),
    ("pv_price_strategy_cheapest_price", "Cena wybranego okna ładowania PV", "PLN/kWh", "mdi:cash-clock"),
    ("pv_price_strategy_price_delta", "Różnica ceny przesunięcia ładowania PV", "PLN/kWh", "mdi:chart-timeline-variant"),
    ("pv_price_strategy_surplus_w", "Nadwyżka PV strategii cenowej", UnitOfPower.WATT, "mdi:transmission-tower-export"),

    # Cele baterii
    ("battery_capacity_kwh", "Pojemność magazynu", UnitOfEnergy.KILO_WATT_HOUR, "mdi:battery-high"),
    ("min_soc", "Minimalny SOC", PERCENT, "mdi:battery-lock"),
    ("emergency_soc", "Awaryjny SOC", PERCENT, "mdi:battery-alert"),
    ("night_reserve_soc", "Rezerwa nocna", PERCENT, "mdi:weather-night"),
    ("self_use_reserve_soc", "Minimalna rezerwa do rana", PERCENT, "mdi:battery-lock"),
    ("morning_target_soc", "Cel poranny", PERCENT, "mdi:weather-sunset-up"),
    ("charge_target_soc", "Cel ładowania", PERCENT, "mdi:battery-plus"),
    ("discharge_target_soc", "Cel rozładowania", PERCENT, "mdi:battery-minus"),
    ("battery_energy_kwh", "Energia w magazynie", UnitOfEnergy.KILO_WATT_HOUR, "mdi:battery"),
    ("available_to_sell_kwh", "Energia dostępna do sprzedaży", UnitOfEnergy.KILO_WATT_HOUR, "mdi:cash-fast"),
    ("free_space_kwh", "Wolne miejsce w magazynie", UnitOfEnergy.KILO_WATT_HOUR, "mdi:battery-outline"),

    # Plan 24h - tylko najważniejsze
    ("plan_now_phase", "Plan faza dnia", None, "mdi:weather-partly-clock"),
    ("plan_recommended_soc", "Plan zalecany SOC", PERCENT, "mdi:battery-check"),
    ("plan_next_action", "Plan następna akcja", None, "mdi:calendar-arrow-right"),
    ("plan_next_action_time", "Plan godzina następnej akcji", None, "mdi:clock-outline"),
    ("plan_next_action_reason", "Plan powód następnej akcji", None, "mdi:text-box-check"),
    ("plan_charge_window", "Plan okno taniego ładowania", None, "mdi:battery-clock"),
    ("plan_sell_window", "Plan okno najlepszej sprzedaży", None, "mdi:cash-clock"),
    ("plan_safe_to_sell_kwh", "Plan bezpieczna energia do sprzedaży", UnitOfEnergy.KILO_WATT_HOUR, "mdi:cash-check"),
    ("plan_safe_export_limit_w", "Plan bezpieczny limit eksportu", UnitOfPower.WATT, "mdi:transmission-tower-export"),
    ("plan_weather_strategy", "Plan strategia pogoda", None, "mdi:weather-cloudy-clock"),

    # Sterowanie falownikiem
    ("inverter_control_enabled", "Sterowanie falownikiem", None, "mdi:power-settings"),
    ("inverter_control_action", "Akcja falownika", None, "mdi:inverter"),
    ("inverter_control_last_result", "Wynik sterowania falownikiem", None, "mdi:check-network"),
    ("inverter_control_executor_mode", "Sterowanie tryb wykonawczy", None, "mdi:state-machine"),
    ("inverter_control_safe_export_limit_w", "Sterowanie bezpieczny limit eksportu", UnitOfPower.WATT, "mdi:transmission-tower-export"),
    ("inverter_control_safe_to_sell_kwh", "Sterowanie bezpieczna energia do sprzedaży", UnitOfEnergy.KILO_WATT_HOUR, "mdi:cash-check"),
    ("inverter_control_weather_lock", "Sterowanie blokada pogodowa", None, "mdi:weather-cloudy-alert"),
    ("inverter_control_last_run", "Sterowanie ostatnie wykonanie", None, "mdi:clock-check"),
    ("inverter_control_dry_run", "Falownik dry-run", None, "mdi:test-tube"),

    # Deye Inspector
    ("inverter_deye_changes", "Deye plan zmian", None, "mdi:compare-horizontal"),
    ("inverter_deye_changed_only", "Deye tylko realne zmiany", None, "mdi:playlist-check"),
    ("inverter_deye_test_mode", "Deye tryb testu", None, "mdi:test-tube"),
    ("inverter_deye_changed_count", "Deye liczba realnych zmian", None, "mdi:counter"),

    # Deye Work Mode
    ("inverter_entity_work_mode", "Deye encja trybu pracy", None, "mdi:form-select"),
    ("inverter_work_mode_current", "Deye aktualny tryb pracy", None, "mdi:form-select"),
    ("inverter_work_mode_target", "Deye docelowy tryb pracy", None, "mdi:target"),
    ("inverter_work_mode_sell_option", "Deye opcja sprzedaży z baterii", None, "mdi:export"),

    # Uczenie EMS - widoczne na karcie
    ("learn_samples", "EMS próbki nauki", None, "mdi:counter"),
    ("learn_runtime_hours", "EMS czas nauki", "h", "mdi:clock-outline"),
    ("learn_confidence", "EMS pewność nauki", PERCENT, "mdi:brain"),
    ("learn_last_update", "EMS ostatnia nauka", None, "mdi:update"),

    ("learn_avg_load_w", "EMS średnie zużycie domu", UnitOfPower.WATT, "mdi:home-lightning-bolt"),
    ("learn_avg_day_load_w", "EMS średnie zużycie dzień", UnitOfPower.WATT, "mdi:white-balance-sunny"),
    ("learn_avg_night_load_w", "EMS średnie zużycie noc", UnitOfPower.WATT, "mdi:weather-night"),
    ("learn_estimated_daily_consumption_kwh", "EMS szacowane zużycie dobowe", UnitOfEnergy.KILO_WATT_HOUR, "mdi:calendar-today"),
    ("learn_estimated_night_consumption_kwh", "EMS szacowane zużycie nocne", UnitOfEnergy.KILO_WATT_HOUR, "mdi:weather-night"),

    ("learn_peak_load_hour", "EMS godzina największego zużycia", None, "mdi:chart-bell-curve"),
    ("learn_peak_load_w", "EMS największe godzinowe zużycie", UnitOfPower.WATT, "mdi:home-lightning-bolt"),
    ("learn_low_load_hour", "EMS godzina najniższego zużycia", None, "mdi:chart-bell-curve-cumulative"),
    ("learn_low_load_w", "EMS najniższe godzinowe zużycie", UnitOfPower.WATT, "mdi:home-lightning-bolt-outline"),
    ("learn_most_common_mode", "EMS najczęstszy tryb", None, "mdi:state-machine"),
    ("learn_pv_forecast_factor", "Korekta prognozy PV", None, "mdi:chart-bell-curve"),
    ("learn_pv_forecast_accuracy", "Realizacja prognozy PV", PERCENT, "mdi:target"),
    ("learn_daily_pv_kwh", "EMS produkcja PV dzisiaj", UnitOfEnergy.KILO_WATT_HOUR, "mdi:solar-power"),
    ("learn_daily_load_kwh", "EMS zużycie domu dzisiaj", UnitOfEnergy.KILO_WATT_HOUR, "mdi:home-lightning-bolt"),
    ("learn_daily_grid_import_kwh", "EMS import z sieci dzisiaj", UnitOfEnergy.KILO_WATT_HOUR, "mdi:transmission-tower-import"),
    ("learn_daily_grid_export_kwh", "EMS eksport do sieci dzisiaj", UnitOfEnergy.KILO_WATT_HOUR, "mdi:transmission-tower-export"),
    ("learn_daily_purchase_cost_pln", "EMS koszt zakupu dzisiaj", "PLN", "mdi:cash-minus"),
    ("learn_daily_sale_value_pln", "EMS wartość sprzedaży dzisiaj", "PLN", "mdi:cash-plus"),
    ("learn_daily_financial_balance_pln", "EMS bilans finansowy dzisiaj", "PLN", "mdi:scale-balance"),
    ("buy_price_source_entity", "Źródło ceny zakupu", None, "mdi:database-arrow-down"),
    ("sell_price_source_entity", "Źródło ceny sprzedaży", None, "mdi:database-arrow-up"),
    ("pv_forecast_today_calibrated", "Skalibrowana prognoza PV dziś", UnitOfEnergy.KILO_WATT_HOUR, "mdi:weather-sunny"),
    ("pv_forecast_tomorrow_calibrated", "Skalibrowana prognoza PV jutro", UnitOfEnergy.KILO_WATT_HOUR, "mdi:weather-sunny-alert"),
    ("optimizer_status", "Optymalizator 24h", None, "mdi:chart-timeline-variant"),
    ("optimizer_dynamic_charge_target_soc", "Dynamiczny cel SOC", PERCENT, "mdi:battery-charging-90"),
    ("optimizer_required_charge_kwh", "Energia wymagana do celu", UnitOfEnergy.KILO_WATT_HOUR, "mdi:battery-plus"),
    ("optimizer_future_pv_surplus_kwh", "Prognozowana nadwyżka PV 24h", UnitOfEnergy.KILO_WATT_HOUR, "mdi:solar-power-variant"),
    ("optimizer_discharge_power_kw", "Planowana moc rozładowania", "kW", "mdi:battery-arrow-down"),
    ("optimizer_sell_window_hours", "Długość dobrego okna sprzedaży", "h", "mdi:clock-outline"),
    ("optimizer_sell_window_capacity_kwh", "Pojemność okna sprzedaży", UnitOfEnergy.KILO_WATT_HOUR, "mdi:transmission-tower-export"),
    ("optimizer_feasible_sale_kwh", "Możliwa sprzedaż w oknie", UnitOfEnergy.KILO_WATT_HOUR, "mdi:cash-fast"),
    ("optimizer_required_sale_hours", "Wymagany czas sprzedaży", "h", "mdi:timer-sand"),
    ("optimizer_recommended_sell_start", "Zalecany start sprzedaży", None, "mdi:clock-start"),
    ("optimizer_expected_trade_profit", "Prognozowany zysk handlu", "PLN", "mdi:cash-check"),
    ("optimizer_recovery_status", "Status wykonania planu", None, "mdi:progress-check"),
    ("optimizer_recovery_reason", "Powód statusu planu", None, "mdi:text-box-check"),
    ("optimizer_plan_24h", "Skrót planu 24h", None, "mdi:calendar-clock"),

    ("learn_avg_buy_price", "EMS średnia cena zakupu", "PLN/kWh", "mdi:cash-plus"),
    ("learn_avg_sell_price", "EMS średnia cena sprzedaży", "PLN/kWh", "mdi:cash-minus"),

    # Bilans od startu nauki - widoczny na karcie
    ("learn_energy_load_kwh", "EMS energia domu", UnitOfEnergy.KILO_WATT_HOUR, "mdi:home-lightning-bolt"),
    ("learn_energy_pv_kwh", "EMS energia PV", UnitOfEnergy.KILO_WATT_HOUR, "mdi:solar-power"),
    ("learn_energy_grid_import_kwh", "EMS energia import", UnitOfEnergy.KILO_WATT_HOUR, "mdi:transmission-tower-import"),
    ("learn_energy_grid_export_kwh", "EMS energia eksport", UnitOfEnergy.KILO_WATT_HOUR, "mdi:transmission-tower-export"),
    ("learn_energy_battery_charge_kwh", "EMS energia ładowania baterii", UnitOfEnergy.KILO_WATT_HOUR, "mdi:battery-arrow-up"),
    ("learn_energy_battery_discharge_kwh", "EMS energia rozładowania baterii", UnitOfEnergy.KILO_WATT_HOUR, "mdi:battery-arrow-down"),
    ("learn_energy_deye_self_kwh", "EMS energia poboru falownika", UnitOfEnergy.KILO_WATT_HOUR, "mdi:power-plug"),
    ("learn_avg_pv_w", "EMS średnia produkcja PV", UnitOfPower.WATT, "mdi:solar-power"),
    ("pv_reality_status", "PV pogoda z produkcji", None, "mdi:weather-sunny-alert"),
    ("pv_reality_score", "PV realna jakość pogody", PERCENT, "mdi:percent"),
    ("pv_reality_expected_w", "PV oczekiwana moc przy pogodzie", UnitOfPower.WATT, "mdi:solar-power"),
    ("pv_reality_lock", "PV blokada rozładowania", None, "mdi:battery-lock"),
    ("pv_reality_reason", "PV powód oceny pogody", None, "mdi:text-box-check"),
    ("pv_reality_installed_kwp", "PV moc instalacji", "kWp", "mdi:solar-power-variant"),
    ("battery_trade_enabled", "Tryb handlu baterią", None, "mdi:cash-sync"),
    ("profit_mode_enabled", "Tryb zarabiania", None, "mdi:finance"),
    ("profit_mode_status", "Tryb zarabiania — status", None, "mdi:finance"),
    ("profit_mode_reason", "Tryb zarabiania — decyzja", None, "mdi:text-box-check"),
    ("profit_mode_cheapest_buy_price", "Najtańszy zakup dla arbitrażu", "PLN/kWh", "mdi:cash-minus"),
    ("profit_mode_best_sell_price", "Najlepsza sprzedaż dla arbitrażu", "PLN/kWh", "mdi:cash-plus"),
    ("profit_mode_profit_per_kwh", "Zysk arbitrażu na kWh", "PLN/kWh", "mdi:cash-check"),
    ("profit_mode_sale_energy_kwh", "Planowana energia sprzedaży", UnitOfEnergy.KILO_WATT_HOUR, "mdi:battery-arrow-down"),
    ("profit_mode_reserve_soc", "Chroniona rezerwa trybu zarabiania", PERCENT, "mdi:battery-lock"),
    ("profit_mode_expected_revenue", "Planowany przychód sprzedaży", "PLN", "mdi:cash-multiple"),
    ("profit_mode_expected_purchase_cost", "Planowany koszt odkupienia", "PLN", "mdi:cash-minus"),
    ("profit_mode_expected_energy_cost", "Planowany koszt energii", "PLN", "mdi:cash-minus"),
    ("profit_mode_expected_cycle_cost", "Planowany koszt baterii", "PLN", "mdi:battery-sync"),
    ("profit_mode_expected_net_profit", "Planowany zysk netto", "PLN", "mdi:finance"),
    (
        "profit_mode_remaining_pv_kwh",
        "Pozostała prognoza PV dla trybu zarabiania",
        UnitOfEnergy.KILO_WATT_HOUR,
        "mdi:solar-power",
    ),
    (
        "profit_mode_remaining_home_consumption_kwh",
        "Pozostałe zużycie domu dla trybu zarabiania",
        UnitOfEnergy.KILO_WATT_HOUR,
        "mdi:home-lightning-bolt",
    ),
    (
        "profit_mode_pv_refill_kwh",
        "Uzupełnienie magazynu z PV",
        UnitOfEnergy.KILO_WATT_HOUR,
        "mdi:battery-charging-medium",
    ),
    (
        "profit_mode_grid_repurchase_kwh",
        "Energia do odkupienia z sieci",
        UnitOfEnergy.KILO_WATT_HOUR,
        "mdi:transmission-tower-import",
    ),
    ("profit_mode_round_trip_efficiency", "Sprawność cyklu magazynu", PERCENT, "mdi:battery-sync"),
    ("profit_mode_forecast_refill_allowed", "Tryb zarabiania — późniejsze uzupełnienie z PV", None, "mdi:solar-power"),
    ("profit_mode_current_good_pv_sale", "Tryb zarabiania — sprzedaż teraz przed ładowaniem PV", None, "mdi:battery-arrow-down"),
    ("profit_mode_current_good_grid_sale", "Tryb zarabiania — sprzedaż przed tanim odkupieniem", None, "mdi:battery-arrow-down"),
    ("profit_mode_grid_refill_allowed", "Tryb zarabiania — odkupienie z sieci opłacalne", None, "mdi:transmission-tower-import"),
    ("profit_mode_max_repurchase_price", "Maksymalna opłacalna cena odkupienia", "PLN/kWh", "mdi:cash-check"),
    ("profit_mode_recharge_target_soc", "SOC do odtworzenia po sprzedaży", PERCENT, "mdi:battery-sync"),
    ("profit_recharge_pending", "Oczekuje odtworzenie energii po sprzedaży", None, "mdi:battery-clock"),
    ("profit_recharge_windows", "Godziny odkupienia energii po sprzedaży", None, "mdi:clock-check"),
    ("profit_recharge_grid_target_soc", "Cel SOC odkupienia energii", PERCENT, "mdi:battery-charging"),
    ("profit_recharge_missing_kwh", "Energia do odkupienia po sprzedaży", UnitOfEnergy.KILO_WATT_HOUR, "mdi:battery-plus"),
    ("profit_recharge_reason", "Decyzja odkupienia energii po sprzedaży", None, "mdi:text-box-check"),
    ("stored_grid_charge_kwh", "Energia w magazynie kupiona z sieci", UnitOfEnergy.KILO_WATT_HOUR, "mdi:battery-plus"),
    ("stored_grid_charge_cost", "Koszt energii kupionej do magazynu", "PLN/kWh", "mdi:cash-minus"),
    ("stored_energy_sale_floor", "Minimalna opłacalna cena sprzedaży magazynu", "PLN/kWh", "mdi:cash-check"),
    ("home_battery_protection", "Ochrona domu bateria zasila dom", None, "mdi:home-battery"),
    ("home_battery_load_w", "Moc baterii dla domu", UnitOfPower.WATT, "mdi:home-lightning-bolt"),
    ("home_battery_protection_reason", "Powód ochrony domu", None, "mdi:text-box-check"),
    ("negative_price_window_status", "Okno ceny ujemnej", None, "mdi:cash-clock"),
    ("negative_price_window_start", "Start ceny ujemnej", None, "mdi:clock-start"),
    ("negative_price_window_end", "Koniec ceny ujemnej", None, "mdi:clock-end"),
    ("negative_price_min_buy_price", "Najniższa cena zakupu w oknie", "PLN/kWh", "mdi:cash-minus"),
    ("negative_price_energy_to_free_kwh", "Energia do zwolnienia przed ceną ujemną", UnitOfEnergy.KILO_WATT_HOUR, "mdi:battery-arrow-down"),
    ("negative_price_required_free_kwh", "Wymagane wolne miejsce na cenę ujemną", UnitOfEnergy.KILO_WATT_HOUR, "mdi:battery-outline"),
    ("negative_price_target_soc_before", "Docelowy SOC przed ceną ujemną", PERCENT, "mdi:battery-sync"),
    ("negative_price_prepare_export_w", "Zalecana moc zwalniania magazynu", UnitOfPower.WATT, "mdi:transmission-tower-export"),
    ("negative_price_strategy", "Strategia ceny ujemnej", None, "mdi:strategy"),
    ("negative_price_reason", "Powód strategii ceny ujemnej", None, "mdi:text-box-check"),
    ("data_quality_status", "Status danych", None, "mdi:database-check"),
    ("data_quality_score", "Wynik jakości danych", PERCENT, "mdi:gauge"),
    ("data_quality_errors", "Błędy danych", None, "mdi:database-alert"),
    ("data_quality_warnings", "Ostrzeżenia danych", None, "mdi:database-eye"),
    ("data_quality_last_ok", "Ostatni poprawny odczyt", None, "mdi:clock-check"),
    ("safe_mode", "SAFE MODE", None, "mdi:shield-alert"),
    ("safe_mode_reason", "Powód SAFE MODE", None, "mdi:text-box-alert"),
    ("safe_mode_action", "Akcja SAFE MODE", None, "mdi:shield-check"),
    ("economic_estimated_sell_profit", "Szacowany zysk sprzedaży", "PLN", "mdi:cash-check"),
    ("economic_sell_ready", "Gotowość sprzedaży ekonomicznej", None, "mdi:battery-arrow-up"),
    ("economic_sell_reason", "Powód ekonomii sprzedaży", None, "mdi:text-box-check"),
    ("cheap_charge_schedule_status", "Tanie ładowanie — status", None, "mdi:battery-clock"),
    ("cheap_charge_windows", "Tanie ładowanie — wybrane godziny", None, "mdi:clock-check"),
    ("cheap_charge_required_hours", "Tanie ładowanie — liczba godzin", "h", "mdi:timer-outline"),
    ("cheap_charge_missing_kwh", "Tanie ładowanie — brakująca energia", UnitOfEnergy.KILO_WATT_HOUR, "mdi:battery-plus"),
    ("grid_savings_windows", "Tani zakup dla domu — godziny", None, "mdi:clock-check"),
    ("grid_savings_planned_kwh", "Tani zakup dla domu — planowana energia baterii", UnitOfEnergy.KILO_WATT_HOUR, "mdi:battery-plus"),
    ("cheap_charge_estimated_power_kw", "Tanie ładowanie — szacowana moc", "kW", "mdi:flash"),
    ("cheap_charge_inverter_power_kw", "Tanie ładowanie — moc falownika", "kW", "mdi:solar-power-variant"),
    ("cheap_charge_battery_c_rate", "Tanie ładowanie — limit C-rate", "C", "mdi:battery-clock"),
    ("cheap_charge_reason", "Tanie ładowanie — decyzja", None, "mdi:text-box-check"),
    ("cheap_charge_predictive_floor_soc", "Tanie ładowanie — przewidywana bezpieczna granica SOC", PERCENT, "mdi:battery-alert"),
    ("cheap_charge_predicted_depletion_by", "Tanie ładowanie — przewidywane osiągnięcie granicy", None, "mdi:clock-alert"),
    ("cheap_charge_predicted_use_kwh", "Tanie ładowanie — przewidywane zużycie do ładowania", UnitOfEnergy.KILO_WATT_HOUR, "mdi:home-lightning-bolt"),
    ("cheap_charge_predictive_precharge", "Tanie ładowanie — wyprzedzające ładowanie", None, "mdi:battery-clock"),
    ("cheap_charge_base_target_soc", "Tanie ładowanie — bazowy cel SOC", PERCENT, "mdi:battery-clock"),
    ("cheap_charge_ready_by_hour", "Tanie ładowanie — horyzont cenowy", "h", "mdi:clock-outline"),
    ("cheap_charge_current_slot_kwh", "Tanie ładowanie — energia bieżącego okna", UnitOfEnergy.KILO_WATT_HOUR, "mdi:battery-charging"),
    ("cheap_charge_bridge_only", "Tanie ładowanie — tylko energia pomostowa", None, "mdi:transfer-right"),
    ("monthly_full_charge_status", "Miesięczne ładowanie do pełna — status", None, "mdi:battery-sync"),
    ("monthly_full_charge_reason", "Miesięczne ładowanie do pełna — decyzja", None, "mdi:text-box-check"),
    ("monthly_full_charge_month", "Miesięczne ładowanie do pełna — miesiąc", None, "mdi:calendar-month"),
    ("monthly_full_charge_windows", "Miesięczne ładowanie do pełna — wybrane godziny", None, "mdi:clock-check"),
    ("monthly_full_charge_target_soc", "Miesięczne ładowanie do pełna — cel SOC", PERCENT, "mdi:battery-charging-100"),
    ("monthly_full_charge_missing_kwh", "Miesięczne ładowanie do pełna — brakująca energia", UnitOfEnergy.KILO_WATT_HOUR, "mdi:battery-plus"),
    ("monthly_full_charge_completed_at", "Miesięczne ładowanie do pełna — ostatnie wykonanie", None, "mdi:calendar-check"),
    ("grid_charge_blocked_by_pv", "Blokada ładowania z sieci przez PV", None, "mdi:transmission-tower-off"),
    ("live_pv_surplus_for_charge_w", "Bieżąca nadwyżka PV dla magazynu", UnitOfPower.WATT, "mdi:solar-power"),
    ("forecast_pv_surplus_for_charge_kwh", "Prognozowana nadwyżka PV dla magazynu", UnitOfEnergy.KILO_WATT_HOUR, "mdi:solar-power"),
    ("economic_battery_cycle_cost", "Koszt cyklu baterii", "PLN/kWh", "mdi:battery-sync"),
    ("mode_candidate", "Kandydat trybu EMS", None, "mdi:swap-horizontal"),
    ("mode_hysteresis", "Histereza trybu EMS", None, "mdi:timer-sync"),
    ("mode_hysteresis_reason", "Powód histerezy trybu", None, "mdi:text-box-clock"),
    ("mode_hold_remaining_minutes", "Pozostały czas trybu EMS", "min", "mdi:timer-sand"),
    ("mode_min_hold_minutes", "Minimalny czas trybu EMS", "min", "mdi:timer-lock"),
    ("deye_driver_safety_status", "Deye driver status bezpieczeństwa", None, "mdi:shield-check"),
    ("deye_driver_block_reason", "Deye driver powód blokady", None, "mdi:shield-alert"),
    ("deye_driver_min_interval_seconds", "Deye minimalny odstęp komend", "s", "mdi:timer-cog"),
    ("deye_driver_max_changes_per_run", "Deye maksymalna liczba zmian", "zmian", "mdi:shield-counter"),
    ("deye_driver_changed_count_runtime", "Deye liczba zmian w cyklu", "zmian", "mdi:counter"),
    ("deye_driver_last_control_hash", "Deye ostatni plan komend", None, "mdi:fingerprint"),
    ("deye_command_confirmation", "Potwierdzenie komend Deye", None, "mdi:check-network"),
    ("deye_command_confirmation_reason", "Powód potwierdzenia Deye", None, "mdi:text-box-check"),
]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]

    async_add_entities(
        HomeOnSensor(coordinator, entry, key, name, unit, icon)
        for key, name, unit, icon in SENSORS
    )


class HomeOnSensor(CoordinatorEntity, SensorEntity):
    def __init__(self, coordinator, entry, key, name, unit, icon):
        super().__init__(coordinator)
        self._key = key
        self._attr_name = f"HomeOn {name}"
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_native_unit_of_measurement = unit
        self._attr_icon = icon
        if key not in MAIN_SENSOR_KEYS:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": "HomeOn Energy Manager",
            "manufacturer": "HomeOn",
            "model": "Energy Manager",
            "sw_version": "1.2.66",
        }

    @property
    def native_value(self):
        if self.coordinator.data is None:
            return None
        value = self.coordinator.data.get(self._key)
        if isinstance(value, str) and len(value) > MAX_STATE_LENGTH:
            return f"{value[:MAX_STATE_LENGTH - 1]}…"
        return value

    @property
    def extra_state_attributes(self):
        data = self.coordinator.data
        if data is None:
            return None
        if self._key == "pro_grid_status":
            return {
                "source": data.get("pro_grid_source"),
                "source_readings_w": data.get("pro_grid_readings", {}),
                "control": "read_only",
            }
        if self._key == "pro_group_status":
            return {
                "members": data.get("pro_group_members", {}),
                "allowed_solar_sell": data.get("pro_group_allowed", []),
                "plan": data.get("pro_group_plan"),
            }
        if self._key == "pv_forecast_status":
            return data.get("pv_forecast_sources")
        value = data.get(self._key)
        if isinstance(value, str) and len(value) > MAX_STATE_LENGTH:
            return {"full_text": value}
        return None
