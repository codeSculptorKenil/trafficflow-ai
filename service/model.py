"""Shared features and portable regression-tree inference."""
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
import gzip
import json
import math
import re
import struct

DEFAULTS = dict(rain_1h=0, snow_1h=0, clouds_all=50, weather_main="Clear", holiday="None")
LIMITS = dict(temp_c=(-80, 65), rain_1h=(0, 300), snow_1h=(0, 300), clouds_all=(0, 100))
WEATHER = {
    "Clear": "Clear", "Clouds": "Clouds", "Rain": "Rain", "Drizzle": "Rain",
    "Thunderstorm": "Rain", "Snow": "Snow", "Mist": "Mist", "Haze": "Mist",
    "Fog": "Other", "Squall": "Other", "Smoke": "Other",
}
GROUPS = sorted(set(WEATHER.values()))
ROAD = "I-94 westbound / ATR 301, Minneapolis–St. Paul"


def validate(payload):
    required = {"date", "hour", "temp_c"}
    if not isinstance(payload, dict) or not required <= payload.keys():
        raise ValueError("Supply date, hour and temp_c in a JSON object.")
    if payload.keys() - required - DEFAULTS.keys():
        raise ValueError("Request contains unsupported fields.")
    values = DEFAULTS | payload
    day = values["date"]
    if not isinstance(day, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day):
        raise ValueError("date must use YYYY-MM-DD.")
    date.fromisoformat(day)
    if type(values["hour"]) is not int or not 0 <= values["hour"] <= 23:
        raise ValueError("hour must be an integer between 0 and 23.")
    for key, (low, high) in LIMITS.items():
        number = values[key]
        if type(number) not in (int, float) or not low <= number <= high:
            raise ValueError(f"{key} must be a number between {low} and {high}.")
    if not isinstance(values["weather_main"], str) or values["weather_main"] not in WEATHER:
        raise ValueError("weather_main must be a supported weather category.")
    if not isinstance(values["holiday"], str) or not 1 <= len(values["holiday"].strip()) <= 80:
        raise ValueError("holiday must be None (as a string) or a holiday name.")
    values["holiday"] = values["holiday"].strip()
    return values


def features(row, enriched=False):
    # Scikit-learn regression trees quantize their inputs to float32.
    day = date.fromisoformat(row["date"])
    dow, hour = day.weekday(), row["hour"]
    weekend = dow >= 5
    holiday = row["holiday"] != "None"
    h, d, m = (math.tau * x / n for x, n in ((hour, 24), (dow, 7), (day.month, 12)))
    weather = WEATHER.get(row["weather_main"], "Other")
    values = [
        math.sin(h), math.cos(h), math.sin(d), math.cos(d), math.sin(m), math.cos(m),
        weekend, holiday, not weekend and hour in (7, 8, 16, 17),
        math.sin(h) * weekend, math.cos(h) * weekend, *(row[key] for key in LIMITS),
        *(weather == group for group in GROUPS),
    ]
    if enriched:
        values.extend([hour, dow, day.month, dow * 24 + hour, day.timetuple().tm_yday])
    return struct.unpack(f"<{len(values)}f", struct.pack(f"<{len(values)}f", *values))


MAJOR_HOLIDAYS = frozenset({
    "Labor Day", "Memorial Day", "Independence Day", "Christmas Day",
    "Thanksgiving Day", "New Years Day",
})


@lru_cache(maxsize=512)
def travel_dates(year):
    november = date(year, 11, 1)
    thanksgiving = november + timedelta(days=(3 - november.weekday()) % 7 + 21)
    return date(year, 7, 4), thanksgiving, date(year, 12, 25)


def residual_inputs(profile, row):
    day = date.fromisoformat(row["date"])
    major_holiday = row["holiday"] in MAJOR_HOLIDAYS
    weekday = 6 if major_holiday else day.weekday()
    typical = profile[day.month - 1][weekday][row["hour"]]
    distances = [(day - event).days for event in travel_dates(day.year)]
    local_offsets = [delta if abs(delta) <= 7 else 8 for delta in distances]
    near_new_year = min((day - date(day.year, 1, 1)).days,
                        (date(day.year, 12, 31) - day).days + 1, 8)
    inputs = (*features(row, True), *local_offsets, near_new_year, major_holiday, typical)
    return typical, inputs


def evaluate(artifact, row):
    typical = 0.0
    if "seasonal_profile" in artifact:
        typical, x = residual_inputs(artifact["seasonal_profile"], row)
    else:
        x = features(row, artifact["enriched"])
    total = artifact["intercept"]
    for tree in artifact["trees"]:
        node = 0
        while tree[node][0] >= 0:
            feature, threshold, left, right = tree[node]
            node = left if x[feature] <= threshold else right
        total += artifact["weight"] * tree[node][1]
    return max(0, round(typical + total))


@lru_cache(maxsize=1)
def load():
    with gzip.open(Path(__file__).with_name("model.json.gz"), "rt") as source:
        return json.load(source)


def predict(payload):
    row = validate(payload)
    artifact = load()
    return dict(
        predicted_vehicles_per_hour=evaluate(artifact, row),
        road_segment=ROAD,
        model_version=artifact["version"],
        prediction_type="weather_scenario_estimate",
    )
