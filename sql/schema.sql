-- NYC weather x traffic pipeline: MySQL schema
-- Apply with:  python -m src.etl.init_db      (safe to re-run)
--
-- Three layers, so every number can be traced back to what the source sent:
--   RAW     exactly what was received (only de-duplicated on its natural key)
--   CLEAN   typed, validated, one row per borough per hour
--   MERGED  weather + traffic joined on (borough, hour_nyc), with features for EDA/modeling
--
-- hour_nyc = start of the hour in NYC local time, no offset
-- (2025-01-20 08:00:00 covers 08:00-08:59).

-- ============================================================ lookups
CREATE TABLE IF NOT EXISTS boroughs (
    borough VARCHAR(20) NOT NULL PRIMARY KEY
);
INSERT IGNORE INTO boroughs (borough) VALUES
    ('Bronx'), ('Brooklyn'), ('Manhattan'), ('Queens'), ('Staten Island');

-- ============================================================ RAW
-- Weather as written by src/pipeline/fetch_historical_weather.py (Open-Meteo archive)
CREATE TABLE IF NOT EXISTS raw_weather_hourly (
    borough          VARCHAR(40) NOT NULL,
    time_nyc         VARCHAR(32) NOT NULL,   -- text exactly as in pipeline.db
    temp_f           DOUBLE,
    feels_like_f     DOUBLE,
    humidity_pct     DOUBLE,
    precip_1h_in     DOUBLE,
    rain_1h_in       DOUBLE,
    snowfall_1h_in   DOUBLE,
    clouds_pct       DOUBLE,
    wind_speed_mph   DOUBLE,
    wind_gust_mph    DOUBLE,
    source           VARCHAR(255),
    loaded_at        TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (borough, time_nyc)
);

-- DOT sensor links (one row per road segment)
CREATE TABLE IF NOT EXISTS traffic_links (
    link_id      VARCHAR(20)  NOT NULL PRIMARY KEY,
    borough      VARCHAR(40),
    link_name    VARCHAR(255),
    first_seen   DATETIME,
    last_seen    DATETIME
);

-- DOT readings per link per hour, as returned by the API (i4gi-tjb9). The API does the
-- counting, so all five boroughs fit (~3,000 rows/day instead of ~35,000 single readings).
-- The counts keep every reading accounted for:
--   readings_total      everything the sensor sent that hour
--   readings_status_ok  of those, status = 0 (the rest were flagged invalid by DOT, status -101)
--   readings_valid      of those, also 0 < speed <= 80 mph and travel_time > 0
CREATE TABLE IF NOT EXISTS raw_traffic_link_hourly (
    link_id                VARCHAR(20) NOT NULL,
    hour_nyc               DATETIME    NOT NULL,
    readings_total         INT,
    readings_status_ok     INT,
    readings_valid         INT,
    avg_speed_valid        DOUBLE,     -- mph, valid readings only
    avg_travel_time_valid  DOUBLE,     -- seconds, valid readings only
    source                 VARCHAR(10),-- api / csv
    loaded_at              TIMESTAMP   NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (link_id, hour_nyc),
    KEY idx_raw_traffic_hour (hour_nyc)
);

-- ============================================================ CLEAN
CREATE TABLE IF NOT EXISTS weather_hourly (
    borough           VARCHAR(20) NOT NULL,
    hour_nyc          DATETIME    NOT NULL,
    temp_f            DOUBLE,
    feels_like_f      DOUBLE,
    humidity_pct      DOUBLE,
    precip_1h_in      DOUBLE,
    precip_3h_in      DOUBLE,
    snowfall_1h_in    DOUBLE,
    snowfall_6h_in    DOUBLE,     -- snow in the last 6 hours (roads stay bad after it stops)
    wind_speed_mph    DOUBLE,
    wind_gust_mph     DOUBLE,
    freezing_flag     TINYINT,    -- temp_f <= 32
    high_precip_flag  TINYINT,    -- precip_3h_in >= 0.25 (same as fetch_historical_weather.py)
    high_wind_flag    TINYINT,    -- wind >= 20 mph or gusts >= 30 mph (same as fetch_historical_weather.py)
    weather_condition VARCHAR(20),-- fair / freezing_dry / rain / freezing_precip / snow
    is_imputed        TINYINT     NOT NULL DEFAULT 0,  -- 1 = hour was missing and filled by interpolation
    PRIMARY KEY (borough, hour_nyc),
    CONSTRAINT fk_weather_borough FOREIGN KEY (borough) REFERENCES boroughs (borough)
);

-- Typical speed of each link (average of its valid readings), used to make a speed
-- index that doesn't jump when sensors go offline
CREATE TABLE IF NOT EXISTS traffic_link_baseline (
    link_id          VARCHAR(20) NOT NULL PRIMARY KEY,
    avg_speed_mph    DOUBLE,
    valid_readings   INT
);

CREATE TABLE IF NOT EXISTS traffic_hourly (
    borough            VARCHAR(20) NOT NULL,
    hour_nyc           DATETIME    NOT NULL,
    readings_total     INT,
    readings_valid     INT,
    links_reporting    INT,        -- links with at least one valid reading this hour
    avg_speed_mph      DOUBLE,     -- plain mean of valid readings (comparable to refresh_traffic.py)
    avg_travel_time_s  DOUBLE,
    speed_index        DOUBLE,     -- mean of (reading speed / that link's typical speed); 1.0 = typical
    low_coverage       TINYINT,    -- 1 = too few links/readings to trust this hour
    PRIMARY KEY (borough, hour_nyc),
    CONSTRAINT fk_traffic_borough FOREIGN KEY (borough) REFERENCES boroughs (borough)
);

-- ============================================================ MERGED
CREATE TABLE IF NOT EXISTS merged_hourly (
    borough               VARCHAR(20) NOT NULL,
    hour_nyc              DATETIME    NOT NULL,
    day_nyc               DATE,
    hour_of_day           TINYINT,
    day_of_week           TINYINT,     -- 0 = Monday
    is_weekday            TINYINT,
    is_holiday            TINYINT,     -- US federal holiday or Dec 24-Jan 1
    day_type              VARCHAR(10), -- workday / offday
    is_rush_hour          TINYINT,     -- workdays 07-10 and 16-19 (same as weather_eda.py)
    month_num             TINYINT,
    winter_season         VARCHAR(9),  -- e.g. 2024-25 for Dec 2024-Feb 2025, NULL outside Dec-Feb
    temp_f                DOUBLE,
    feels_like_f          DOUBLE,
    precip_1h_in          DOUBLE,
    precip_3h_in          DOUBLE,
    snowfall_1h_in        DOUBLE,
    snowfall_6h_in        DOUBLE,
    wind_speed_mph        DOUBLE,
    wind_gust_mph         DOUBLE,
    freezing_flag         TINYINT,
    high_precip_flag      TINYINT,
    high_wind_flag        TINYINT,
    weather_condition     VARCHAR(20),
    avg_speed_mph         DOUBLE,
    speed_index           DOUBLE,
    links_reporting       INT,
    low_coverage          TINYINT,
    baseline_speed_index  DOUBLE,      -- typical fair-weather index for this borough, day type and hour
    speed_anomaly_pct     DOUBLE,      -- % faster (+) or slower (-) than that baseline
    PRIMARY KEY (borough, hour_nyc),
    KEY idx_merged_hour (hour_nyc)
);

-- ============================================================ bookkeeping
CREATE TABLE IF NOT EXISTS etl_runs (
    run_id       INT          NOT NULL AUTO_INCREMENT PRIMARY KEY,
    step         VARCHAR(40)  NOT NULL,
    params       VARCHAR(255),
    rows_in      INT,
    rows_out     INT,
    status       VARCHAR(10)  NOT NULL,
    message      TEXT,
    started_at   DATETIME     NOT NULL,
    finished_at  DATETIME
);
