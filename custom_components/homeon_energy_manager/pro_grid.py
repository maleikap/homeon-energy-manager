"""Read-only pilot for the common connection of independent Deye inverters."""

from collections.abc import Callable
import math


PRO_GRID_OFF = "off"
PRO_GRID_DEYE_SUM = "deye_sum"
PRO_GRID_EXTERNAL = "external_meter"
PRO_GRID_MAX_AGE_S = 120


def build_pro_grid_balance(
    *,
    source: str,
    deye_import_positive: list[str] | tuple[str, ...],
    deye_export_positive: list[str] | tuple[str, ...],
    external_entity: str,
    external_import_positive: bool,
    coverage_confirmed: bool,
    read_power_w: Callable[[str, int], float | None],
) -> dict:
    """Return a signed balance (+import) from exactly one selected source."""
    data = {
        "pro_grid_source": source,
        "pro_grid_status": "WYŁĄCZONE",
        "pro_grid_reason": "Podgląd wspólnego przyłącza jest wyłączony",
        "pro_grid_net_w": None,
        "pro_grid_import_w": None,
        "pro_grid_export_w": None,
        "pro_grid_readings": {},
    }
    if source == PRO_GRID_OFF:
        return data

    data["pro_grid_status"] = "BRAK POMIARU"
    if source == PRO_GRID_DEYE_SUM:
        entities = [(entity, 1) for entity in deye_import_positive]
        entities += [(entity, -1) for entity in deye_export_positive]
        if len(entities) < 2:
            data["pro_grid_reason"] = "Wybierz co najmniej dwie encje Grid Power"
            return data
        if len({entity for entity, _ in entities}) != len(entities):
            data["pro_grid_reason"] = "Ta sama encja Grid Power została wybrana więcej niż raz"
            return data
    elif source == PRO_GRID_EXTERNAL:
        if not external_entity:
            data["pro_grid_reason"] = "Wybierz encję mocy netto licznika przyłącza"
            return data
        entities = [(external_entity, 1 if external_import_positive else -1)]
    else:
        data["pro_grid_reason"] = "Nieobsługiwane źródło bilansu"
        return data

    missing, readings = [], {}
    for entity, sign in entities:
        value = read_power_w(entity, PRO_GRID_MAX_AGE_S)
        if value is None or not math.isfinite(value):
            missing.append(entity)
            readings[entity] = None
        else:
            readings[entity] = value * sign
    data["pro_grid_readings"] = readings
    if missing:
        data["pro_grid_reason"] = ("Brak aktualnego pomiaru mocy: " + ", ".join(missing))[:240]
        return data

    net_w = round(math.fsum(readings.values()), 1)
    data.update({
        "pro_grid_status": "PODGLĄD" if coverage_confirmed else "DO WERYFIKACJI",
        "pro_grid_reason": (
            "Zakres pomiaru potwierdzony przez użytkownika; tryb tylko do odczytu"
            if coverage_confirmed else
            "Potwierdź, że wybrane pomiary obejmują całe przyłącze i się nie dublują"
        ),
        "pro_grid_net_w": net_w,
        "pro_grid_import_w": max(0.0, net_w),
        "pro_grid_export_w": max(0.0, -net_w),
    })
    return data
