from datetime import date, datetime
import unittest

from scenario_context import LOCAL, daily_pattern, forecast_weather, suggested_weather


class ScenarioContextTests(unittest.TestCase):
    def test_dates_use_recorded_or_seasonal_weather(self):
        for day, source in [(date(2018, 9, 12), "Recorded weather"), (date(2030, 1, 16), "Typical weather")]:
            with self.subTest(day=day):
                conditions, actual_source, _ = suggested_weather(day, 17)
                self.assertEqual(source, actual_source)
                self.assertNotIn("traffic_volume", conditions)
                self.assertEqual(len(daily_pattern(day)), 24)

    def test_forecast_units_and_wall_clock(self):
        when = datetime(2026, 12, 7, 18, tzinfo=LOCAL)
        forecast = dict(time=[int(when.timestamp())], temperature_2m=[-2.0], rain=[0.25],
                        showers=[0.5], snowfall=[0.4], cloud_cover=[90], weather_code=[71])
        weather = forecast_weather(forecast, when.date(), 18)
        self.assertEqual(weather["snow_1h"], 4)
        self.assertEqual(weather["rain_1h"], .75)
        self.assertEqual(weather["weather_main"], "Snow")
        with self.assertRaises(ValueError):
            forecast_weather(forecast, when.date(), 19)
