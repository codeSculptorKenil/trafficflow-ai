"""Historical scenario defaults, daily traffic profiles and optional forecast weather."""
from collections import Counter, defaultdict
import csv
from datetime import date, datetime, timezone
from functools import lru_cache
import gzip
import json
from pathlib import Path
from statistics import mean, median
from urllib.parse import urlencode
from urllib.request import urlopen
from zoneinfo import ZoneInfo

from service.model import LIMITS, validate

LOCAL = ZoneInfo("America/Chicago")
WEATHER_FIELDS = ("weather_main", *LIMITS)


@lru_cache(maxsize=1)
def history():
    by_hour = {}
    weather_groups = defaultdict(list)
    traffic_groups = defaultdict(list)
    holidays = {}
    with gzip.open(Path(__file__).with_name("station_history.csv.gz"), "rt") as source:
        for row in csv.DictReader(source):
            day = date.fromisoformat(row["date"])
            hour = int(row["hour"])
            conditions = {k: float(row[k]) for k in LIMITS}
            conditions["clouds_all"] = int(conditions["clouds_all"])
            conditions["weather_main"] = row["weather_main"]
            count = float(row["traffic_volume"])
            by_hour[day, hour] = conditions, count
            weather_groups[day.month, hour].append((day, conditions))
            traffic_groups[day.month, day.weekday(), hour].append(count)
            if row["holiday"] != "None":
                holidays[day] = row["holiday"]
    return by_hour, weather_groups, traffic_groups, holidays


def calendar_holiday(day):
    recorded = history()[3].get(day)
    if recorded:
        return recorded
    fixed = {(1, 1): "New Years Day", (7, 4): "Independence Day",
             (11, 11): "Veterans Day", (12, 25): "Christmas Day"}
    name = fixed.get((day.month, day.day))
    if name:
        return name
    week = (day.day - 1) // 7 + 1
    named = {(1, 0, 3): "Martin Luther King Jr Day", (2, 0, 3): "Washingtons Birthday",
             (9, 0, 1): "Labor Day", (10, 0, 2): "Columbus Day", (11, 3, 4): "Thanksgiving Day"}
    if day.month == 5 and day.weekday() == 0 and day.day >= 25:
        return "Memorial Day"
    return named.get((day.month, day.weekday(), week), "None")


@lru_cache(maxsize=288)
def typical_weather(month, hour):
    rows = history()[1][month, hour]
    category = Counter(conditions["weather_main"] for _, conditions in rows).most_common(1)[0][0]
    same_weather = [r for r in rows if r[1]["weather_main"] == category]
    typical_temp = median(conditions["temp_c"] for _, conditions in same_weather)
    _, representative = min(same_weather, key=lambda r: abs(r[1]["temp_c"] - typical_temp))
    return representative, len(rows)


def suggested_weather(day, hour):
    observed = history()[0].get((day, hour))
    if observed is not None:
        return dict(observed[0]), "Recorded weather", "Station dataset · selected date and hour"
    weather, n = typical_weather(day.month, hour)
    return dict(weather), "Typical weather", (
        f"Representative observation from {n:,} {day:%B} records at {hour:02}:00, 2012–2018."
    )


def daily_pattern(day):
    groups = history()[2]
    return [(mean(values), len(values)) if (values := groups.get((day.month, day.weekday(), hour))) else (None, 0)
            for hour in range(24)]


CODE_GROUPS = {"Clear": (0, 1), "Clouds": (2, 3), "Fog": (45, 48), "Drizzle": (51, 53, 55, 56, 57),
               "Rain": (61, 63, 65, 66, 67, 80, 81, 82), "Snow": (71, 73, 75, 77, 85, 86),
               "Thunderstorm": (95, 96, 99)}
CODE_WEATHER = {code: weather for weather, codes in CODE_GROUPS.items() for code in codes}


def fetch_forecast(day):
    params = urlencode(dict(latitude=44.96, longitude=-93.20, start_date=day.isoformat(),
                            end_date=day.isoformat(), timezone="America/Chicago", timeformat="unixtime",
                            hourly="temperature_2m,rain,showers,snowfall,cloud_cover,weather_code"))
    with urlopen("https://api.open-meteo.com/v1/forecast?" + params, timeout=4) as reply:
        return json.load(reply)["hourly"]


def forecast_weather(hourly, day, hour):
    # A date and wall-clock hour alone cannot specify a repeated or skipped DST hour.
    times = [datetime.fromtimestamp(t, timezone.utc).astimezone(LOCAL) for t in hourly["time"]]
    matches = [i for i, t in enumerate(times) if t.date() == day and t.hour == hour]
    if len(matches) != 1:
        raise ValueError("Forecast hour missing or ambiguous.")
    i = matches[0]
    row = dict(temp_c=hourly["temperature_2m"][i], rain_1h=hourly["rain"][i] + hourly["showers"][i],
               snow_1h=round(hourly["snowfall"][i] * 10, 2), clouds_all=hourly["cloud_cover"][i],
               weather_main=CODE_WEATHER[hourly["weather_code"][i]])
    validated = validate(dict(date=day.isoformat(), hour=hour, **row))
    return {key: validated[key] for key in WEATHER_FIELDS}
