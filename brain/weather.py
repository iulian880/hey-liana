"""Weather now and for the next days, from Open-Meteo (free, no key, non-commercial use)."""
from __future__ import annotations

import json
from typing import Any, Callable, Optional
from urllib.parse import urlencode

from tools import Tool, ToolError, fetch_json

GEOCODE = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST = "https://api.open-meteo.com/v1/forecast"

# WMO weather interpretation codes, as documented by Open-Meteo.
SKY = {
    0: "clear", 1: "mainly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "rime fog",
    51: "light drizzle", 53: "drizzle", 55: "dense drizzle", 56: "light freezing drizzle", 57: "freezing drizzle",
    61: "slight rain", 63: "rain", 65: "heavy rain", 66: "light freezing rain", 67: "heavy freezing rain",
    71: "slight snow", 73: "snow", 75: "heavy snow", 77: "snow grains",
    80: "slight showers", 81: "showers", 82: "violent showers", 85: "slight snow showers", 86: "heavy snow showers",
    95: "thunderstorm", 96: "thunderstorm with slight hail", 97: "heavy thunderstorm", 99: "thunderstorm with heavy hail",
}
NOW_FIELDS = {
    "temperature_2m": "temperature_c", "apparent_temperature": "feels_like_c",
    "precipitation": "precipitation_mm", "wind_speed_10m": "wind_kmh",
}
DAY_FIELDS = {
    "temperature_2m_min": "min_c", "temperature_2m_max": "max_c",
    "precipitation_probability_max": "rain_chance_percent", "precipitation_sum": "precipitation_mm",
    "wind_speed_10m_max": "wind_max_kmh",
}


def weather_tool(home_city: Optional[str], *, fetch: Callable[..., Any] = fetch_json) -> Tool:
    def run(city: Optional[str] = None) -> str:
        wanted = (city or home_city or "").strip()
        if not wanted:
            raise ToolError("no home city is set (HOME_CITY); ask the user which city they mean")
        found = fetch(f"{GEOCODE}?{urlencode({'name': wanted, 'count': 1, 'language': 'ro', 'format': 'json'})}")
        if not found.get("results"):
            raise ToolError(f"no place called {wanted!r} was found")
        place = found["results"][0]
        data = fetch(f"{FORECAST}?" + urlencode({
            "latitude": place["latitude"], "longitude": place["longitude"], "timezone": "auto", "forecast_days": 7,
            "current": ",".join([*NOW_FIELDS, "weather_code"]), "daily": ",".join([*DAY_FIELDS, "weather_code"]),
        }))
        now, daily = data["current"], data["daily"]
        return json.dumps({
            "place": ", ".join(filter(None, [place["name"], place.get("country")])),
            "now": {"local_time": now["time"], "sky": SKY.get(now["weather_code"], "unknown"),
                    **{name: now[field] for field, name in NOW_FIELDS.items()}},
            "days": [
                {"date": date, "sky": SKY.get(daily["weather_code"][i], "unknown"),
                 **{name: daily[field][i] for field, name in DAY_FIELDS.items()}}
                for i, date in enumerate(daily["time"])
            ],
        }, ensure_ascii=False)

    default = f"Without a city it uses {home_city}." if home_city else "The home city is not set."
    return Tool(
        "weather",
        f"Current weather and a 7-day forecast. Use it for any weather question instead of a web search. {default}",
        {"city": {"type": "string", "maxLength": 80, "description": "City name, only if the user named one."}},
        (), run,
    )
