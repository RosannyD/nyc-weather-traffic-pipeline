# Congestion-change forecaster (6 hours ahead)

Predicts the % change in travel time six hours from now and explains it (weather, time of day, historical pattern).
Reads the team's `data/pipeline.db`; run everything from this folder.

    pip install -r ../../../requirements.txt              # adds matplotlib; other pins already there
    python main.py --db ../../../data/pipeline.db          # backtest (chronological 80/20) + sample forecast card
    python main.py --db ../../../data/pipeline.db --live   # train on everything, forecast from the newest traffic hour
    python main.py                                         # synthetic demo data (4 years, car + subway + LIRR)
    python test_adapter.py ../../../data/pipeline.db       # plumbing check (real weather + FAKE traffic fixture)

## How it connects to the existing pipeline
| Pipeline table | Used for |
|---|---|
| `weather_historical` (Queens by default) | training weather: temp, rain, snowfall, snow cover (derived) |
| `traffic_historical` (written by `refresh_traffic.py`) | car travel time = `route_miles / weighted mean speed * 60` (Queens + Manhattan by default) |
| `weather_6h_features` | the weather forecast fed into `--live` predictions (3-hour totals converted to per-hour) |

`pipeline_adapter.py` is the only file that knows about the database; the model never touches SQL.
Percent change does not depend on `--route-miles`; it only scales the minutes shown.

## Subway and LIRR (added)
`../../../refresh_mta.py` collects hourly **subway ridership** (corridor stations, MTA Subway Hourly Ridership) and
**LIRR trip-level max occupancy** into `subway_hourly` / `lirr_hourly`, the same way `refresh_traffic.py` fills
`traffic_historical`. Run `python refresh_mta.py inspect --source lirr` first to see the real LIRR column names, then
`python refresh_mta.py collect --source both --start 2025-11-01`. The adapter turns them into **crowding indexes**
(100 = a typical weekday peak hour), so subway/LIRR forecasts say "crowding +X%", not minutes, and the
recommendations never claim they would be faster than driving. `python mta_weather_eda.py <db>` compares each hour with
its typical value by weather condition (snow / rain / freezing / clear), like the team's weather EDA.
`python test_mta.py <db>` runs all of it against a mocked API (invented data).

## What is real vs. missing
- **Car: real data** once `refresh_traffic.py` has filled `traffic_historical` (the copy of `pipeline.db` I received did not have that table, only a 1,000-row `traffic_raw` snapshot).
- **Subway / LIRR:** the database only has `subway_raw` (monthly delays by line). Open data has no hourly travel time, so subway/LIRR use crowding indexes from `refresh_mta.py`. Modes are picked up automatically from the tables that exist. LIRR is aggregated across the whole system (the column names that would allow filtering to Jamaica/Penn trips are unverified).
- Demand columns are optional; without them the model uses time-of-day and historical patterns only.

## Caveats
- Traffic history starts 2025-11-01, so there is only one winter. A chronological 80/20 split puts the test set in autumn with no snow; the snow-hour metrics will be blank. Use `--train-end` to hold out a snowy stretch once more history exists.
- Training uses historical weather plus simulated forecast error; `--live` uses OpenWeather forecasts, which behave differently.
- `snowfall_1h_in` is assumed to be inches of snow (about 10:1 snow-to-water); confirm with whoever wrote `fetch_historical_weather.py`.
- `--live` warns when `weather_6h_features` is not about six hours after the newest traffic hour.
