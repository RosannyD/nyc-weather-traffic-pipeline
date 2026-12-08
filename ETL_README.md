# ETL, MySQL & EDA

Stores the team's weather and traffic data for **all five boroughs** in MySQL, cleans it, merges it into
one hourly table, and checks whether weather and traffic speed are related.

![pipeline](docs/pipeline.svg)

| Layer | Tables | What happens |
|---|---|---|
| **Raw** | `raw_weather_hourly`, `traffic_links`, `raw_traffic_link_hourly` | Data as received, with every reading counted |
| **Clean** | `weather_hourly`, `traffic_link_baseline`, `traffic_hourly` | Validated, one row per borough per hour |
| **Merged** | `merged_hourly` | Weather + traffic joined, with calendar features and the speed anomaly |

**This branch holds only the ETL, MySQL & EDA files.** The inputs stay with the roles that own them:
weather from `data/pipeline.db` on `dev` (Weather role), traffic from the same NYC DOT feed as
`refresh_traffic.py` on `data/Traffic_Citi`. Subway & LIRR and Citi Bike plug into the merge step once
they're posted (section 7).

---

## 1. Setup (once)

```bash
git fetch origin
git checkout feature/etl-mysql
pip install -r requirements-etl.txt
```

Copy one block of `.env.mysql.example` into `.env` (already git-ignored): the shared team database
(section 6) or a MySQL server on your own computer. To download traffic, **add a free NYC Open Data app
token** as `NYC_APP_TOKEN` (https://data.cityofnewyork.us/profile/edit/developer_settings): without it
the API often answers 503, and the downloads take much longer.

You don't need to copy the weather data: `extract_weather` reads `data/pipeline.db` straight from
`origin/dev` with git (into a temp file, so nothing is added to this branch). Outside the repo or
offline, pass `--sqlite PATH` to a copy of the file.

## 2. Run everything

```bash
python -m src.etl.run_pipeline --winters 2024-2026     # 2 winters, ~20 min
python -m src.etl.run_pipeline --winters 2021-2026     # all 5 winters the weather covers, ~50 min
```

This runs schema → extract → clean → merge → quality report: weather for all five boroughs, plus DOT
traffic for every Dec-Feb in the range (121 sensor links, ~35,000 readings a day). Start with
`--winters 2024-2026` to check everything works, then run the full range.

Then open `notebooks/eda_weather_traffic.ipynb` and **Run All**. Charts go to `reports/figures/`.

Re-running is safe: raw tables are upserted on their keys, clean and merged tables are rebuilt.

## 3. Individual steps

| Command | Does |
|---|---|
| `python -m src.etl.init_db` | create the database, tables (safe to re-run) |
| `python -m src.etl.extract_weather` | `data/pipeline.db` (from `dev`) → `raw_weather_hourly` |
| `python -m src.etl.extract_traffic --winters 2024-2026` | DOT API → `traffic_links`, `raw_traffic_link_hourly` (all boroughs) |
| `python -m src.etl.extract_traffic --start 2025-01-13 --end 2025-01-19` | a specific date range |
| `python -m src.etl.extract_traffic --winters 2024-2026 --borough Queens` | one borough only |
| `python -m src.etl.extract_traffic --from-csv data/processed/nyc_traffic_latest_clean.csv` | load `refresh_traffic.py` output |
| `python -m src.etl.clean` | raw → clean (`clean weather` / `clean traffic` for one) |
| `python -m src.etl.merge` | clean → `merged_hourly` |
| `python -m src.etl.quality_checks` | report → `reports/quality_report.txt` |
| `python -m src.etl.export_csv` | `merged_hourly` → `reports/exports/` (`--all` for every table) |

Every step is logged in the `etl_runs` table (rows in/out, what was dropped, errors).

## 4. Cleaning rules

### Weather (`clean.py`, pandas)
- Borough names standardised; rows with an unknown borough dropped.
- Timestamps parsed to NYC local time and floored to the hour; duplicate hours dropped.
- Impossible values set to NULL (e.g. temperature outside −30..115 °F, rain outside 0..5 in/h).
- Missing hours added back; gaps of up to 3 hours interpolated and marked `is_imputed = 1`.
- Derived: `precip_3h_in`, `snowfall_6h_in`, flags (team thresholds: freezing ≤ 32 °F, heavy precipitation
  ≥ 0.25 in in 3 h, high wind ≥ 20 mph or gusts ≥ 30 mph) and one `weather_condition` label:
  `snow` (snow in last 6 h) → `freezing_precip` → `rain` → `freezing_dry` (≤ 32 °F) → `fair`.

### Traffic (`extract_traffic.py` counts, `clean.py` SQL)
What the real DOT data looks like (checked Dec 2024 to Feb 2026):
- **121 sensor links:** Manhattan 25, Bronx 24, Brooklyn 10, Queens 37, Staten Island 25. Each reports about every 5 minutes.
- **Many readings are flagged invalid** (`status = -101`): about 25% citywide on a sample day, and about half in Manhattan.
- **Sensors drop out for months.** In Manhattan, the West Side Highway, 12th Ave and Lincoln Tunnel links went dark between 2024 and 2025.
- **The feed has outages.** The week of Dec 22, 2024 has about 80% fewer readings than normal.

How it's handled:
- The API totals readings **per link per hour** on its side (`raw_traffic_link_hourly`), so five winters
  stay small (~1.5M rows instead of ~16M single readings). Each row keeps three counts:
  `readings_total`, `readings_status_ok` (status 0) and `readings_valid`. Every reading is accounted for.
- A reading is **valid** if `status = 0`, `0 < speed ≤ 80` mph and `travel_time > 0` (team rule).
- `avg_speed_mph` = mean of valid readings, matching `refresh_traffic.py`.
- **`speed_index`** = mean of (link speed ÷ that link's typical speed), weighted by readings. A plain
  average jumps when a fast or slow sensor goes offline; the index doesn't. 1.0 = typical for those roads.
- `low_coverage = 1` when fewer than 3 links report, or the hour has under 40% of that borough's usual
  valid readings (a partial outage). These hours are left out of the analysis.

### Merge (`merge.py`)
- Weather is the hourly spine; traffic is LEFT JOINed on `(borough, hour_nyc)`.
- Calendar: `day_of_week`, `is_holiday` (US federal + Dec 24-Jan 1), `day_type` (workday/offday),
  `is_rush_hour` (workdays 07-10 and 16-19), `winter_season` ("2024-25" = Dec 2024-Feb 2025).
- **`speed_anomaly_pct`** (the team's main traffic measure): % faster (+) or slower (−) than the median
  fair-weather speed index for the same borough, day type and hour of day. This removes the rush-hour
  cycle, which otherwise hides weather effects, because freezing hours are mostly at night when roads are empty.
  Because each borough is measured against its own normal, boroughs can be pooled or compared directly.

## 5. EDA notebook

`notebooks/eda_weather_traffic.ipynb` (settings in the first cell: boroughs, winter only, holidays):

1. Data coverage per borough: working sensors over time, outage days shaded
2. Why the raw correlation misleads (daily speed cycle vs when freezing hours happen)
3. Spearman correlation heatmap: weather vs raw speed and speed anomaly, all boroughs and each borough
4. Speed anomaly by temperature (5 °F bins, 95% CI; rush hours vs other hours)
5. Speed anomaly by weather condition (all hours vs workday rush), and **5b** the same per borough
6. Workday hour-by-hour speed pattern: fair vs freezing vs rain/snow
7. Does snow keep slowing traffic after it stops? (1-24 h windows)
8. Hour-by-hour timeline of the biggest snowstorm, one line per borough
9. Significance tests vs fair weather, pooled and per borough → `reports/eda_tests*.csv`
10. A plain-text summary generated from the numbers

**Preview with real data.** The same method was run in a browser on Manhattan only, winters 2024-25 and
2025-26. These are preliminary numbers; your notebook run on all five boroughs is the real result.

| Condition | Speed vs fair-weather normal |
|---|---|
| Freezing, dry | about the same (−1.4% vs −1.4% above freezing) |
| Extreme cold, below 15 °F | 8-14% slower |
| Rain | about 6% slower |
| Snow, workday rush hour | about 9% *faster* (probably fewer cars) |

Caveat: DOT sensors cover highways, bridges and tunnels, not local streets.

## 6. Shared team database

One shared MySQL-compatible database on **TiDB Cloud Starter** (free, 5 GiB, no credit card; this
pipeline uses well under 1 GiB). Aiven's free MySQL tier no longer takes new databases.
Only the ETL owner writes to it; everyone else gets a read-only login.

1. Create a Starter instance at tidbcloud.com → **Connect** → **Public**; set a root password.
2. In `.env`, use Option A from `.env.mysql.example` with your root login (`MYSQL_PORT=4000`, `MYSQL_SSL=true`).
3. Create everything plus the read-only login (user names must use your instance prefix):
   ```bash
   python -m src.etl.init_db --create-reader xxxxxxxxxx.reader --reader-password 'pick-a-strong-one'
   python -m src.etl.run_pipeline --winters 2021-2026
   ```
4. Send teammates the host and reader login **privately** (never in the repo).

Connecting (all need TLS):
- **R:** `DBI::dbConnect(RMariaDB::MariaDB(), host=..., port=4000, dbname="nyc_pipeline", user="xxxxxxxxxx.reader", password=..., ssl.ca="/etc/ssl/cert.pem")`
  (Windows: download the CA file from the TiDB Connect dialog and use its path), then `dbGetQuery(con, "SELECT * FROM merged_hourly")`.
- **Tableau Desktop:** MySQL connector, port 4000, tick **Require SSL**, table `merged_hourly`.
- **Tableau Public** can't connect to databases: `python -m src.etl.export_csv` and share the CSV.
- **Python:** reader login in `.env` with `MYSQL_SSL=true`, then `src.etl.db.get_engine()`.

## 7. Adding Subway & LIRR and Citi Bike

Expected input files (one row per borough per hour; `hour_nyc` = start of the hour, NYC local time,
`YYYY-MM-DD HH:00:00`; borough names exactly `Bronx`, `Brooklyn`, `Manhattan`, `Queens`, `Staten Island`):

| File | Columns | Source |
|---|---|---|
| `subway_hourly.csv` | `borough, hour_nyc, ridership, transfers` | MTA Subway Hourly Ridership (`wujg-7c2s` 2020-2024, `5wq4-mkjj` 2025+), `transit_mode = subway` |
| `lirr_daily.csv` | `date, ridership` | MTA Daily Ridership and Traffic (`sayj-mze2`), `mode = LIRR` (daily, systemwide only) |
| `citibike_hourly.csv` | `borough, hour_nyc, trips, member_trips, casual_trips, ebike_trips` | Citi Bike trip files (s3.amazonaws.com/tripdata), by trip start hour; stations mapped to boroughs with Borough Boundaries (`gthc-hcne`) |

Once a source is in the repo:
1. `sql/schema.sql`: add its raw and clean tables (`subway_hourly`, `lirr_daily`, `citibike_hourly`).
2. `extract_<source>.py`: load the role's output into the raw table.
3. `clean.py`: a `clean_<source>()` step keyed on `(borough, hour_nyc)`; LIRR on the date.
4. `merge.py`: LEFT JOIN it onto the weather spine like traffic.
5. Notebook: add ridership/trips to the correlation and condition charts.
Nothing already built changes.
