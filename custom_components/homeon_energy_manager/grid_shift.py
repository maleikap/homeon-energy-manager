"""Schedule cheap grid energy to replace forecast expensive household imports."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class GridShiftHour:
    start: datetime
    buy_price: float
    avoided_price: float
    net_load_kwh: float
    hours: float


def plan_grid_shift(
    hours: list[GridShiftHour],
    *,
    stored_kwh: float,
    floor_kwh: float,
    ceiling_kwh: float,
    charge_kw: float,
    charge_efficiency: float,
    discharge_efficiency: float,
    cycle_cost: float,
) -> list[float]:
    """Return battery-side kWh to buy in each hour, above the reserve plan.

    Use existing battery energy and forecast PV first. Only move an unmet
    demand to an earlier hour if the simulated import savings pay for the
    entire additional charge, including losses and battery wear.
    """
    allocations = [0.0] * len(hours)

    def simulate() -> tuple[list[float], list[float]]:
        energy = max(0.0, stored_kwh - floor_kwh)
        capacity = max(0.0, ceiling_kwh - floor_kwh)
        imports, headroom = [], []
        for hour, allocation in zip(hours, allocations):
            if hour.net_load_kwh >= 0.0:
                supplied = min(hour.net_load_kwh, energy * discharge_efficiency)
                energy -= supplied / discharge_efficiency
                imports.append(hour.net_load_kwh - supplied)
            else:
                # The planning limit applies to grid charging only, not PV.
                pv_charge = -hour.net_load_kwh * charge_efficiency
                energy += min(max(0.0, capacity - energy), pv_charge)
                imports.append(0.0)
            energy += min(max(0.0, capacity - energy), allocation)
            headroom.append(max(0.0, capacity - energy))
        return imports, headroom

    imports, headroom = simulate()
    for demand, hour in enumerate(hours):
        if imports[demand] <= 0.05:
            continue
        for candidate in sorted(range(demand), key=lambda i: (hours[i].buy_price, i)):
            source = hours[candidate]
            # Negative prices keep their existing dedicated handling.
            if source.buy_price <= 0.0 or source.net_load_kwh < 0.0:
                continue
            unit_cost = source.buy_price / charge_efficiency + cycle_cost * discharge_efficiency
            if unit_cost / discharge_efficiency + 0.01 >= hour.avoided_price:
                break
            addition = min(
                sum(imports[candidate + 1:demand + 1]) / discharge_efficiency,
                charge_kw * source.hours - allocations[candidate],
                headroom[candidate],
            )
            if addition <= 0.05:
                continue
            allocations[candidate] += addition
            new_imports, new_headroom = simulate()
            saved_pln = sum(
                (imports[i] - new_imports[i]) * later.avoided_price
                for i, later in enumerate(hours)
            )
            if saved_pln > addition * (unit_cost + 0.01 * discharge_efficiency):
                imports, headroom = new_imports, new_headroom
                if imports[demand] <= 0.05:
                    break
            else:
                allocations[candidate] -= addition
    return allocations
