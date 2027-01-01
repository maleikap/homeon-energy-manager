"""Coordinated Solar Sell permissions for two independent Deye inverters."""

from dataclasses import dataclass
import math


SAFE_WORK_MODES = {"zero export to load", "zero export to ct"}
GROUP_READBACK_MAX_AGE_S = 600
GROUP_PRICE_MAX_AGE_S = 7200
GROUP_EXPORT_RECOVERY_S = 180


@dataclass(frozen=True)
class ExportMember:
    switch: str
    on: bool | None
    grid_present: bool
    work_mode: str
    cap_w: float | None


@dataclass(frozen=True)
class ExportDecision:
    status: str
    reason: str
    allowed: tuple[str, ...] = ()
    budget_w: float = 0.0
    # One opening per cycle, and stops never wait on the start interval.
    commands: tuple[tuple[str, bool], ...] = ()


def plan_group_export(
    members: tuple[ExportMember, ExportMember],
    *,
    limit_w: float,
    measured_export_w: float | None,
    sell_price: float | None,
    minimum_price: float,
    daylight: bool,
    confirmed: bool,
    ready: bool,
    recovery: bool = False,
) -> ExportDecision:
    """Budget worst-case caps; never grant a limit by dividing a live reading."""
    first, second = members
    if not first.switch or not second.switch or first.switch == second.switch:
        return ExportDecision("BŁĘDNA KONFIGURACJA", "Wybierz dwa różne przełączniki Solar Sell")

    def stop(status: str, reason: str) -> ExportDecision:
        return ExportDecision(
            status, reason,
            commands=tuple((member.switch, False) for member in members if member.on is True),
        )

    if not confirmed:
        return stop("BLOKADA", "Nie potwierdzono zakresu pomiaru i limitów obu falowników")
    if not ready:
        return stop("BLOKADA", "Brak wymaganych danych lub aktywny konflikt z inną strategią")
    if not all(member.grid_present for member in members):
        return stop("BLOKADA", "Brak potwierdzenia obecności sieci dla obu Deye")
    if any(member.on is None for member in members):
        return stop("BLOKADA", "Brak świeżego stanu Solar Sell co najmniej jednego Deye")
    if any(member.work_mode.strip().casefold() not in SAFE_WORK_MODES for member in members):
        return stop("BLOKADA", "Oba Deye muszą pracować w zweryfikowanym trybie Zero Export To Load lub To CT")
    if not math.isfinite(limit_w) or limit_w <= 0:
        return stop("BLOKADA", "Ustaw potwierdzony dopuszczalny eksport całego przyłącza")
    if measured_export_w is None or not math.isfinite(measured_export_w) or measured_export_w < 0:
        return stop("BLOKADA", "Brak aktualnego wspólnego pomiaru eksportu")
    if measured_export_w > limit_w or recovery:
        return stop("PRZEKROCZENIE LIMITU", "Zatrzymuję zgodę na eksport po przekroczeniu limitu przyłącza")
    if any(member.cap_w is None or not math.isfinite(member.cap_w) or member.cap_w <= 0 for member in members):
        return stop("BLOKADA", "Nie odczytano dwóch dodatnich, aktualnych limitów sprzętowych Max Sell Power")
    if not daylight or sell_price is None or not math.isfinite(sell_price) or not math.isfinite(minimum_price):
        return stop("BEZ SPRZEDAŻY", "Brak słońca lub aktualnej ceny sprzedaży")
    if sell_price <= 0 or sell_price < minimum_price:
        return stop("BEZ SPRZEDAŻY", "Cena sprzedaży nie osiąga progu dla eksportu PV")

    budget = math.fsum((float(first.cap_w), float(second.cap_w)))
    if budget > limit_w:
        return stop("BLOKADA", "Suma ustawionych limitów Max Sell Power przekracza limit przyłącza")

    allowed = (first.switch, second.switch)
    opening = next((member.switch for member in members if not member.on), None)
    return ExportDecision(
        "ZGODA DLA OBU",
        "Nadwyżka PV przy dodatniej cenie i w granicach wspólnego budżetu przyłącza",
        allowed, budget, ((opening, True),) if opening else (),
    )
