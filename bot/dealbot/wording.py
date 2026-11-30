"""Dates and needs as the chat words them, shared by replies and wardrobe cards."""

from __future__ import annotations

from datetime import date

from .cards import money
from .i18n import t
from .profile import Need

_MONTHS_EN = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def format_date(iso_date: str, language: str) -> str:
    try:
        day = date.fromisoformat(iso_date[:10])
    except ValueError:
        return iso_date
    if language == "en":
        return f"{day.day} {_MONTHS_EN[day.month - 1]} {day.year}"
    return day.strftime("%d.%m.%Y")


def format_need(need: Need, language: str) -> str:
    parts = [need.item]
    if need.size:
        parts.append(t(language, "need_size", size=need.size))
    if need.max_price is not None:
        parts.append(t(language, "need_price", price=money(need.max_price)))
    if need.deadline:
        parts.append(t(language, "need_deadline", date=format_date(need.deadline, language)))
    return " · ".join(parts)
