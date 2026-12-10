"""Streamlit dashboard for hourly traffic scenarios and historical context."""
from datetime import date, datetime
from html import escape
import os
from pathlib import Path
from urllib.error import HTTPError

import streamlit as st

from client import local_predict, remote_predict
from service.model import WEATHER
from scenario_context import (LOCAL, calendar_holiday, daily_pattern, fetch_forecast,
                              forecast_weather, history, suggested_weather)

ROOT = Path(__file__).resolve().parent
st.set_page_config(page_title="TrafficFlow AI · I-94 Westbound", layout="wide")
st.html(ROOT / "dashboard.css")

st.html("""
<header class="tf-hero">
  <div class="tf-roadscape" aria-hidden="true"><div class="tf-highway">
    <i class="tf-median"></i><i class="tf-sensor"></i>
  </div></div>
  <div class="tf-tag">I-94 Westbound &nbsp; / &nbsp; Station ATR 301</div>
  <h1>TrafficFlow <span>AI</span></h1>
  <p>Hourly traffic estimates for the Minneapolis–St. Paul corridor.</p>
</header>
""")


@st.cache_data(ttl=1800, max_entries=16, show_spinner=False)
def forecast_day(day):
    return fetch_forecast(day)


def choose_time(current):
    now = datetime.now(LOCAL)
    st.session_state.scenario_day = now.date() if current else date(2018, 9, 12)
    st.session_state.scenario_hour = now.hour if current else 17


def show_pattern(day, hour, pattern):
    values = [v for v, n in pattern if n]
    if not values:
        return
    highest = max(values)
    peak = next(h for h, (value, _) in enumerate(pattern) if value == highest)
    bars = []
    for h, (value, n) in enumerate(pattern):
        if not n:
            bars.append('<i title="No recorded hours"></i>')
            continue
        active = ' class="active"' if h == hour else ""
        bars.append(f'<i{active} style="height:{100 * value / highest:.2f}%" '
                    f'title="{h:02}:00 · {value:,.0f} vehicles/hour · {n} observations"></i>')
    st.html(f"""
    <section class="tf-chart">
      <div class="tf-kicker">Station history · 2012–2018</div>
      <h3>Traffic through the day</h3>
      <p>Mean recorded volume for {day:%A}s in {day:%B}. Dark green marks {hour:02}:00.</p>
      <div class="tf-bars" role="img" aria-label="Hourly traffic profile. Highest average at {peak:02}:00.">
        {''.join(bars)}
      </div>
      <div class="tf-axis" aria-hidden="true"><span class="tf-tick">00h</span>
        <span class="tf-tick">06h</span><span class="tf-tick">12h</span>
        <span class="tf-tick">18h</span><span class="tf-tick">23h</span></div>
      <p>Highest historical average &nbsp;<b>{peak:02}:00 · {highest:,.0f} vehicles/hour</b></p>
    </section>
    """)


now = datetime.now(LOCAL)
st.session_state.setdefault("scenario_day", now.date())
st.session_state.setdefault("scenario_hour", now.hour)
controls, output = st.columns([1.12, 1], gap="medium")
with controls, st.container(border=True, key="scenario_controls"):
    st.header("Choose a time")
    left, right = st.columns(2)
    left.button("Use current hour", on_click=choose_time, args=(True,), width="stretch")
    right.button("Try a recorded hour", on_click=choose_time, args=(False,), width="stretch")
    left, right = st.columns(2)
    day = left.date_input("Date in Minneapolis", key="scenario_day", min_value=date(1900, 1, 1),
                          max_value=date(2100, 12, 31))
    hour = right.selectbox("Hour · local time", range(24), key="scenario_hour", format_func=lambda h: f"{h:02}:00")
    weather, source, note = suggested_weather(day, hour)
    if 0 <= (day - now.date()).days < 7:
        if st.toggle("Use hourly weather forecast", key="use_forecast"):
            try:
                weather = forecast_weather(forecast_day(day), day, hour)
            except (OSError, KeyError, IndexError, ValueError, TypeError):
                st.warning("Forecast unavailable for this hour. Using the historical suggestion below.")
            else:
                source, note = "Forecast weather", "Forecast grid near I-94 · updated at most every 30 minutes"
                st.caption("Weather data by [Open-Meteo](https://open-meteo.com/).")
    holiday = calendar_holiday(day)
    st.html(f"""
      <section class="tf-conditions">
        <div class="tf-kicker">{source}</div>
        <h3>{escape(weather['weather_main'])} &nbsp;·&nbsp; {weather['temp_c']:.1f} °C</h3>
        <p>Rain {weather['rain_1h']:g} mm &nbsp;·&nbsp; Snow {weather['snow_1h']:g} mm
        &nbsp;·&nbsp; Cloud {weather['clouds_all']:g}%</p>
        <p>{escape(note)}</p>
      </section>
    """)
    if holiday != "None":
        st.caption(f"Calendar holiday · {holiday}")
    payload = dict(date=day.isoformat(), hour=hour, **weather, holiday=holiday)
    custom = st.toggle("Customize these conditions", key="customize")
    signature = (day, hour, source, tuple(weather.items()), custom)
    if st.session_state.get("input_context") != signature:
        st.session_state.input_context = signature
        st.session_state.pop("custom_conditions", None)
        if custom:
            for key, value in (weather | {"holiday": holiday}).items():
                st.session_state["edit_" + key] = value

    if custom:
        with st.form("custom_weather", border=False):
            left, right = st.columns(2)
            left.number_input("Temperature (°C)", -80.0, 65.0, step=.5, key="edit_temp_c")
            right.selectbox("Weather", tuple(WEATHER), key="edit_weather_main")
            left, right = st.columns(2)
            left.number_input("Hourly rain (mm)", 0.0, 300.0, step=.5, key="edit_rain_1h")
            right.number_input("Hourly snow (mm)", 0.0, 300.0, step=.5, key="edit_snow_1h")
            st.slider("Cloud cover (%)", 0, 100, key="edit_clouds_all")
            st.text_input("Holiday name", key="edit_holiday", max_chars=80)
            if st.form_submit_button("Apply custom conditions", type="primary", width="stretch"):
                st.session_state.custom_conditions = {
                    key: st.session_state["edit_" + key] for key in (*weather, "holiday")
                }
        overrides = st.session_state.get("custom_conditions")
        if overrides is not None:
            payload.update(overrides)
            source = "Custom conditions"

aws_endpoint = os.getenv("TRAFFICFLOW_ENDPOINT")
endpoint = aws_endpoint or os.getenv("TRAFFICFLOW_LOCAL_API", "http://127.0.0.1:8000/predict")
request_key = (endpoint, payload)
if st.session_state.get("request_key") != request_key:
    prediction, error = None, None
    try:
        send = remote_predict if aws_endpoint else local_predict
        prediction = send(endpoint, payload)
    except HTTPError as exc:
        error = ("Check the scenario inputs and apply your changes." if exc.code == 400
                 else f"The prediction API returned HTTP {exc.code}.")
    except ValueError as exc:
        error = str(exc)
    except Exception:
        error = "Prediction service unavailable. Check that the API is running and retry."
    st.session_state.estimate = prediction, error
    st.session_state.request_key = request_key

prediction, error = st.session_state.estimate
pattern = daily_pattern(day)
avg, n = pattern[hour]
with output:
    if error:
        st.error(error)
        if st.button("Retry estimate"):
            st.session_state.pop("request_key", None)
            st.rerun()
    else:
        count = prediction["predicted_vehicles_per_hour"]
        st.html(f"""
        <section class="tf-result" aria-label="Scenario estimate">
          <div class="tf-kicker">Estimated traffic</div><div class="tf-count">{count:,}</div>
          <div class="tf-unit">vehicles per hour</div>
          <div class="tf-facts">{day:%a, %b %d, %Y} &nbsp;·&nbsp; {hour:02}:00 local
          &nbsp;·&nbsp; {escape(source)}<br>{escape(payload['weather_main'])}
          &nbsp;·&nbsp; {payload['temp_c']:g} °C</div>
        </section>
        """)
        if avg:
            diff = count - avg
            st.metric("Typical count at this hour", f"{avg:,.0f} veh/h",
                      delta=f"{diff/avg:+.1%} estimated vs. typical",
                      delta_color="off")
            st.caption(f"Based on {n} recorded {day:%A}s in {day:%B} at {hour:02}:00.")
        observation = history()[0].get((day, hour))
        if observation is not None:
            st.caption(f"Actual count for this date and hour · {observation[1]:,.0f} vehicles.")
        with st.expander("About this estimate"):
            st.write("The model learned from 2012–2018 traffic on westbound I-94. Hourly volume measures vehicles passing the sensor. It does not measure speed or travel time.")
            st.caption(f"Model version · {prediction['model_version']}")

show_profile_col, nearby_col = st.columns([1.12, 1], gap="medium")
with show_profile_col:
    show_pattern(day, hour, pattern)
with nearby_col:
    nearby = [(v, h) for h, (v, size) in enumerate(pattern) if size and 0 < abs(h - hour) <= 2]
    if nearby and avg:
        other, alternate = min(nearby)
        change = (other - avg) / avg
        st.html(f"""
        <section class="tf-chart tf-nearby">
          <div class="tf-kicker">Within two hours</div><h3>Compare nearby times</h3>
          <p>Lowest nearby historical average on the same day</p>
          <div class="tf-alternative">{alternate:02}:00 <small>{other:,.0f} vehicles/hour</small></div>
          <p>{abs(change):.0%} {'lower' if change < 0 else 'higher' if change > 0 else 'different'}
          than the {hour:02}:00 historical average.</p>
        </section>
        """)
        st.button(f"Explore {alternate:02}:00", key="explore_hour",
                  on_click=st.session_state.update, kwargs={"scenario_hour": alternate})
