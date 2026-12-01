---
name: weather
description: How to look up current weather and forecasts for a location using the run_command tool and public HTTP weather endpoints.
active: false
---
Use `run_command` with `curl` to query a public, no-auth weather endpoint. Prefer Open-Meteo for structured data:

1. Resolve the location to coordinates. Use the Open-Meteo geocoding endpoint:

   curl -s "https://geocoding-api.open-meteo.com/v1/search?name=<LOCATION>&count=1"

   This returns `results[0].latitude`, `results[0].longitude`, `city`, and `country`. If there are no results, say the location could not be found and ask for a city name.

2. Fetch the current conditions with the Open-Meteo forecast endpoint (JSON, no API key):

   curl -s "https://api.open-meteo.com/v1/forecast?latitude=<LAT>&longitude=<LON>&current=temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,weather_code,wind_speed_10m"

3. For a short forecast, add `&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max&forecast_days=5` and read the `daily` arrays.

4. Translate `weather_code` values to plain language (WMO codes: 0 = clear sky, 1-3 = mainly clear to overcast, 45/48 = fog, 51-67 = drizzle or rain, 71-77 = snow, 80-82 = rain showers, 95-99 = thunderstorm) and report temperature in °C unless the user asked for °F (add `&temperature_unit=fahrenheit` instead).

Notes:

- If `curl` is unavailable or the network fails, fall back to `curl -s "https://wttr.in/<LOCATION>?format=3"` for a one-line summary, or `curl -s "https://wttr.in/<LOCATION>"` for a plain-text report.
- Quote the location in the URL (spaces become `%20` or use `--data-urlencode` with `-G`).
- Keep answers short: state the place, the current temperature and feel-like, sky conditions, and anything notable (rain, wind). Offer a multi-day forecast only if asked.
