"""Henter og ekspanderer iCloud-kalender (ICS) for en gitt uke.

Håndterer gjentakende avtaler (RRULE/RDATE/EXDATE/RECURRENCE-ID via
recurring_ical_events), heldagsavtaler over flere dager og tidsavtaler som
krysser midnatt. Logger aldri innholdet i avtalene.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import icalendar
import recurring_ical_events
import requests

OSLO = ZoneInfo("Europe/Oslo")


@dataclass
class Event:
    title: str
    start: datetime | date
    end: datetime | date      # eksklusiv slutt (som i ICS)
    all_day: bool


def normalize_url(url: str) -> str:
    url = url.strip()
    if url.lower().startswith("webcal://"):
        url = "https://" + url[len("webcal://"):]
    return url


def _to_oslo(value: datetime) -> datetime:
    if value.tzinfo is None:          # "flytende" tid: tolkes som lokal tid
        return value.replace(tzinfo=OSLO)
    return value.astimezone(OSLO)


def fetch_ics() -> bytes | None:
    url = os.environ.get("ICAL_URL")
    if not url:
        return None
    r = requests.get(normalize_url(url), timeout=30)
    r.raise_for_status()
    return r.content


def events_between(ics: bytes, start: date, end: date) -> list[Event]:
    """Alle avtaler som overlapper [start, end) (datoer i Oslo-tid)."""
    cal = icalendar.Calendar.from_ical(ics)
    t0 = datetime.combine(start, time.min, OSLO)
    t1 = datetime.combine(end, time.min, OSLO)
    out: list[Event] = []
    for comp in recurring_ical_events.of(cal).between(t0, t1):
        status = str(comp.get("STATUS", "")).upper()
        if status == "CANCELLED":
            continue
        title = str(comp.get("SUMMARY", "")).strip() or "(uten tittel)"
        dtstart = comp.get("DTSTART").dt
        dtend_prop = comp.get("DTEND")
        if dtend_prop is not None:
            dtend = dtend_prop.dt
        elif comp.get("DURATION") is not None:
            dtend = dtstart + comp.get("DURATION").dt
        else:
            dtend = dtstart + (timedelta(days=1) if not isinstance(dtstart, datetime) else timedelta(0))

        if isinstance(dtstart, datetime):
            s, e = _to_oslo(dtstart), _to_oslo(dtend if isinstance(dtend, datetime)
                                                else datetime.combine(dtend, time.min))
            if e <= s:
                e = s + timedelta(minutes=30)
            out.append(Event(title, s, e, False))
        else:
            e = dtend if not isinstance(dtend, datetime) else dtend.date()
            if e <= dtstart:
                e = dtstart + timedelta(days=1)
            out.append(Event(title, dtstart, e, True))
    out.sort(key=lambda ev: (not ev.all_day, ev.start if ev.all_day else ev.start.timestamp()))
    return out


def sample_events(monday: date) -> list[Event]:
    """Demoavtaler for lokal forhåndsvisning uten ICAL_URL."""
    def at(day: int, h: int, m: int = 0) -> datetime:
        return datetime.combine(monday + timedelta(days=day), time(h, m), OSLO)

    return [
        Event("Vinterferie", monday + timedelta(days=3), monday + timedelta(days=9), True),
        Event("Bursdag Ola", monday + timedelta(days=1), monday + timedelta(days=2), True),
        Event("Søppeltømming", monday + timedelta(days=1), monday + timedelta(days=2), True),
        Event("Tannlege", at(0, 8, 15), at(0, 9), False),
        Event("Fotballtrening", at(0, 17, 30), at(0, 19), False),
        Event("Foreldremøte", at(1, 18), at(1, 19, 30), False),
        Event("Jobbmøte", at(2, 9), at(2, 10, 30), False),
        Event("Lunsj med Kari", at(2, 10), at(2, 11, 30), False),
        Event("Svømming", at(2, 16), at(2, 17), False),
        Event("Middag hos besteforeldre", at(4, 17), at(4, 20), False),
        Event("Kino", at(5, 20, 30), at(6, 0, 30), False),
        Event("Tidlig fly", at(6, 5, 30), at(6, 8), False),
    ]
