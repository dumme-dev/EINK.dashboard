"""Henter vær fra Open-Meteo (ingen nøkkel)."""

from __future__ import annotations

import os
from datetime import date, datetime

import requests

DEFAULT_LAT = "59.29"
DEFAULT_LON = "11.06"


def fetch_weather() -> dict:
    lat = os.environ.get("WEATHER_LAT") or DEFAULT_LAT
    lon = os.environ.get("WEATHER_LON") or DEFAULT_LON
    params = {
        "latitude": lat,
        "longitude": lon,
        "current": "temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,"
                   "weather_code,wind_speed_10m,is_day",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,sunrise,sunset,precipitation_sum",
        "timezone": "Europe/Oslo",
        "forecast_days": 7,
        "wind_speed_unit": "ms",
    }
    r = requests.get("https://api.open-meteo.com/v1/forecast", params=params, timeout=20)
    r.raise_for_status()
    return r.json()


def parse_weather(raw: dict) -> dict:
    cur = raw["current"]
    d = raw["daily"]
    days = []
    for i, day in enumerate(d["time"]):
        days.append({
            "date": date.fromisoformat(day),
            "code": d["weather_code"][i],
            "tmax": d["temperature_2m_max"][i],
            "tmin": d["temperature_2m_min"][i],
            "precip": d["precipitation_sum"][i],
            "sunrise": datetime.fromisoformat(d["sunrise"][i]),
            "sunset": datetime.fromisoformat(d["sunset"][i]),
        })
    return {
        "current": {
            "temp": cur["temperature_2m"],
            "feels": cur["apparent_temperature"],
            "humidity": cur["relative_humidity_2m"],
            "wind": cur["wind_speed_10m"],
            "precip": cur["precipitation"],
            "code": cur["weather_code"],
            "is_day": bool(cur["is_day"]),
        },
        "days": days,
    }
