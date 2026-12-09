"""Norsk formatering og oversettelse av WMO-værkoder."""

from __future__ import annotations

UKEDAGER = ["mandag", "tirsdag", "onsdag", "torsdag", "fredag", "lørdag", "søndag"]
UKEDAGER_KORT = ["Man", "Tir", "Ons", "Tor", "Fre", "Lør", "Søn"]
MÅNEDER = ["januar", "februar", "mars", "april", "mai", "juni", "juli",
           "august", "september", "oktober", "november", "desember"]

MINUS = "−"

# WMO-kode -> (beskrivelse, dagikon, nattikon). Ikoner er Erik Flowers weather-icons.
WMO: dict[int, tuple[str, str, str]] = {
    0: ("Klart", "wi-day-sunny", "wi-night-clear"),
    1: ("Lettskyet", "wi-day-sunny-overcast", "wi-night-alt-partly-cloudy"),
    2: ("Delvis skyet", "wi-day-cloudy", "wi-night-alt-cloudy"),
    3: ("Overskyet", "wi-cloudy", "wi-cloudy"),
    45: ("Tåke", "wi-day-fog", "wi-night-fog"),
    48: ("Rimtåke", "wi-day-fog", "wi-night-fog"),
    51: ("Lett yr", "wi-day-sprinkle", "wi-night-alt-sprinkle"),
    53: ("Yr", "wi-day-sprinkle", "wi-night-alt-sprinkle"),
    55: ("Tett yr", "wi-sprinkle", "wi-sprinkle"),
    56: ("Underkjølt yr", "wi-day-sleet", "wi-night-alt-sleet"),
    57: ("Underkjølt yr", "wi-sleet", "wi-sleet"),
    61: ("Lett regn", "wi-day-rain", "wi-night-alt-rain"),
    63: ("Regn", "wi-rain", "wi-rain"),
    65: ("Kraftig regn", "wi-rain", "wi-rain"),
    66: ("Underkjølt regn", "wi-rain-mix", "wi-rain-mix"),
    67: ("Underkjølt regn", "wi-rain-mix", "wi-rain-mix"),
    71: ("Lett snø", "wi-day-snow", "wi-night-alt-snow"),
    73: ("Snø", "wi-snow", "wi-snow"),
    75: ("Kraftig snø", "wi-snow", "wi-snow"),
    77: ("Snøkorn", "wi-snow", "wi-snow"),
    80: ("Lette regnbyger", "wi-day-showers", "wi-night-alt-showers"),
    81: ("Regnbyger", "wi-showers", "wi-showers"),
    82: ("Kraftige regnbyger", "wi-showers", "wi-showers"),
    85: ("Lette snøbyger", "wi-day-snow", "wi-night-alt-snow"),
    86: ("Snøbyger", "wi-snow", "wi-snow"),
    95: ("Torden", "wi-thunderstorm", "wi-thunderstorm"),
    96: ("Torden med hagl", "wi-storm-showers", "wi-storm-showers"),
    99: ("Torden med hagl", "wi-hail", "wi-hail"),
}

# Glyf-kodepunkter i weathericons-fonten
ICON_CODES = {
    "wi-day-sunny": "f00d", "wi-night-clear": "f02e", "wi-day-sunny-overcast": "f00c",
    "wi-night-alt-partly-cloudy": "f081", "wi-day-cloudy": "f002", "wi-night-alt-cloudy": "f086",
    "wi-cloudy": "f013", "wi-day-fog": "f003", "wi-night-fog": "f04a", "wi-fog": "f014",
    "wi-day-sprinkle": "f00b", "wi-night-alt-sprinkle": "f02b", "wi-sprinkle": "f01c",
    "wi-day-sleet": "f0b2", "wi-night-alt-sleet": "f0b4", "wi-sleet": "f0b5",
    "wi-day-rain": "f008", "wi-night-alt-rain": "f028", "wi-rain": "f019", "wi-rain-mix": "f017",
    "wi-day-snow": "f00a", "wi-night-alt-snow": "f02a", "wi-snow": "f01b",
    "wi-day-showers": "f009", "wi-night-alt-showers": "f029", "wi-showers": "f01a",
    "wi-thunderstorm": "f01e", "wi-storm-showers": "f01d", "wi-hail": "f015",
    "wi-sunrise": "f051", "wi-sunset": "f052", "wi-humidity": "f07a", "wi-strong-wind": "f050",
    "wi-raindrop": "f078", "wi-umbrella": "f084", "wi-thermometer": "f055", "wi-time-4": "f08d",
    "wi-na": "f07b",
}


def wmo(code: int | None, is_day: bool = True) -> tuple[str, str]:
    """Returnerer (beskrivelse, ikon-glyf) for en WMO-kode."""
    if code is None or int(code) not in WMO:
        return ("Ukjent", chr(int(ICON_CODES["wi-na"], 16)))
    text, day, night = WMO[int(code)]
    return text, glyph(day if is_day else night)


def glyph(name: str) -> str:
    return chr(int(ICON_CODES[name], 16))


def num(value: float | None, decimals: int = 1) -> str:
    """Tall med komma som desimaltegn og ekte minustegn."""
    if value is None:
        return "–"
    s = f"{value:.{decimals}f}".replace(".", ",")
    return s.replace("-", MINUS)


def temp(value: float | None) -> str:
    if value is None:
        return "–"
    v = round(value)
    if v == 0:
        v = 0  # unngå "−0"
    return f"{v}°".replace("-", MINUS)


def duration(seconds: float) -> str:
    minutes = int(round(seconds / 60))
    return f"{minutes // 60} t {minutes % 60:02d} min"


def long_date(d) -> str:
    return f"{UKEDAGER[d.weekday()].capitalize()} {d.day}. {MÅNEDER[d.month - 1]}"
