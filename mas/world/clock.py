"""Simulation time: tick → hour → day → season (README_WORLD_SIMULATION §3)."""

from __future__ import annotations

from typing import Literal

TimeOfDay = Literal["morning", "midday", "afternoon", "evening", "night"]
Season = Literal["spring", "summer", "autumn", "winter"]
SEASONS: tuple[Season, ...] = ("spring", "summer", "autumn", "winter")


def hour(tick: int, ticks_per_day: int) -> float:
    """Hour of day in [0, 24)."""
    return (tick % ticks_per_day) * 24.0 / ticks_per_day


def day(tick: int, ticks_per_day: int) -> int:
    return tick // ticks_per_day


def time_of_day(tick: int, ticks_per_day: int) -> TimeOfDay:
    h = hour(tick, ticks_per_day)
    if h < 6 or h >= 22:
        return "night"
    if h < 10:
        return "morning"
    if h < 14:
        return "midday"
    if h < 18:
        return "afternoon"
    return "evening"


def season(tick: int, ticks_per_day: int, days_per_season: int) -> Season:
    return SEASONS[(day(tick, ticks_per_day) // days_per_season) % 4]


def is_day_start(tick: int, ticks_per_day: int) -> bool:
    return tick > 0 and tick % ticks_per_day == 0
