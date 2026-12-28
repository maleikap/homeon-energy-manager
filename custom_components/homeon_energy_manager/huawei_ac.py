"""Power budget and Deye current quantization for opportunistic AC charging."""

import math


AC_TO_BATTERY = 0.90
GRID_EXPORT_MARGIN_W = 50.0


def huawei_charge_budget_w(
    surplus_w: float,
    *,
    grid_import_signed_w: float | None,
    active_charge_ac_w: float = 0.0,
) -> float:
    """Cap draw by Huawei production and, only if verified, site headroom."""
    if grid_import_signed_w is None:
        return surplus_w
    # Keep a small export margin when increasing charge. Don't subtract that
    # margin repeatedly from an already balanced charging current.
    correction = -grid_import_signed_w
    if correction > 0.0:
        correction = max(0.0, correction - GRID_EXPORT_MARGIN_W)
    return max(0.0, min(surplus_w, active_charge_ac_w + correction))


def huawei_charge_current_a(
    budget_w: float,
    voltage_v: float,
    limit_a: float,
    *,
    minimum_a: float = 0.0,
    step_a: float = 1.0,
) -> float:
    """Round down to a supported setpoint, never up to a hardware minimum."""
    if voltage_v <= 0.0 or step_a <= 0.0:
        return 0.0
    limit = min(limit_a, budget_w * AC_TO_BATTERY / voltage_v)
    if limit <= 0.0 or limit < minimum_a:
        return 0.0
    steps = math.floor((limit - minimum_a) / step_a + 1e-9)
    return max(0.0, round(minimum_a + steps * step_a, 6))
