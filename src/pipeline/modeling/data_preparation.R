library(DBI)
library(RSQLite)

# Connect to the SQLite database
con <- dbConnect(
    SQLite(),
    "data/pipeline.db",
    flags = SQLITE_RO
)

# Retrieve historical traffic
historical_traffic <- dbReadTable(con, "traffic_historical")

# Inspect historical traffic
#print(head(historical_traffic))
#print(dim(historical_traffic))
#print(names(historical_traffic))


# Display available tables
#print(dbListTables(con))

# Load weather data
weather <- dbReadTable(con, "weather_6h_features")

# Display column names
#print(names(weather))

# Display first 6 rows
#print(head(weather))

# Check dataset dimensions
#print(dim(weather))

# Count records per borough
#print(table(weather$borough))

# Check historical weather table size
#print(dbGetQuery(con, "SELECT COUNT(*) FROM weather_historical"))

# Load historical weather data
historical_weather <- dbReadTable(con, "weather_historical")

# Inspect column names
#print(names(historical_weather))

# Preview historical data
#print(head(historical_weather))

# Check missing values in each column
#print(colSums(is.na(historical_weather)))

# Check duplicate rows
#print(sum(duplicated(historical_weather)))

# Count records per borough
#print(table(historical_weather$borough))

# Find column names shared by both dataframes
common_features <- intersect(
    names(historical_weather),
    names(weather)
)
#print(common_features)

predictors <- setdiff(
    common_features,
    c('borough','time_nyc')
)
#print(predictors)

# Check predictor data types in historical weather
#print(sapply(historical_weather[predictors], class))

# Check predictor data types in forecast weather
#print(sapply(weather[predictors], class))

# Inspect historical weather timestamps
#print(head(historical_weather$time_nyc))

# Inspect forecast weather timestamps
#print(head(weather$time_nyc))

# Check duplicate borough and timestamp combinations
#print(sum(duplicated(
    #historical_weather[c("borough", "time_nyc")]
#)))

# Match forecast timestamp format to historical local time
weather$time_nyc <- substr(weather$time_nyc, 1, 19)

# Display updated timestamps
#print(head(weather$time_nyc))

historical_weather$snow_flag <- as.integer(
    historical_weather$snowfall_1h_in >0
)

weather$snow_flag <- as.integer(
    weather$snow_3h_mm > 0
)

library(dplyr)

historical_weather <- historical_weather %>%
    group_by(borough) %>%
    arrange(time_nyc, .by_group = TRUE) %>%
    mutate(
        snow_flag = as.integer(
            snow_flag == 1 |
            lag(snow_flag, 1, default = 0) == 1 |
            lag(snow_flag, 2, default = 0) == 1
        )
    ) %>%
    ungroup()

weather$high_precip_flag <- as.integer(
    weather$precip_3h_in >= 0.25
)
weather$high_wind_flag <- as.integer(
    weather$wind_speed_mph >= 20 |
    weather$wind_gust_mph >= 30
)
predictors <- union(predictors,"snow_flag")
#print(predictors)

# Check whether all predictors exist in both dataframes
#print(all(predictors %in% names(historical_weather)))
#print(all(predictors %in% names(weather)))

# Check for missing or infinite values
#print(colSums(!is.finite(as.matrix(historical_weather[predictors]))))
#print(colSums(!is.finite(as.matrix(weather[predictors]))))

# Count final predictors
#print(length(predictors))
# Identify missing predictors in historical data
#print(setdiff(predictors, names(historical_weather)))

# Identify missing predictors in forecast data
#print(setdiff(predictors, names(weather)))
dbDisconnect(con)

# Standardize timestamp column name
historical_traffic <- historical_traffic %>%
    rename(time_nyc = hour)

# Inspect timestamp formats
#print(head(historical_traffic$time_nyc))
#print(head(historical_weather$time_nyc))

# Merge historical weather and traffic
merged_data <- inner_join(
    historical_weather,
    historical_traffic,
    by = c("borough", "time_nyc"),
    relationship = "one-to-one"
)

# Inspect merged dataset
#print(as.data.frame(head(merged_data)))
#print(dim(merged_data))
#print(names(merged_data))

# Check records per borough
#print(table(merged_data$borough))

# Check missing values
#print(colSums(is.na(merged_data)))

# Check duplicate records
#print(sum(duplicated(merged_data)))

# Check date range
#print(range(merged_data$time_nyc))

# Check how many traffic records matched
#print(nrow(historical_traffic))
#print(nrow(merged_data))

# Check missing values and duplicate records
#print(colSums(is.na(merged_data)))
#print(sum(duplicated(merged_data)))

# Check historical date range
#print(range(merged_data$time_nyc))

# Check how many traffic records matched
#print(nrow(historical_traffic))
#print(nrow(merged_data))

# Interpret timestamps as NYC local time
merged_data$time_nyc <- as.POSIXct(
    merged_data$time_nyc,
    format = "%Y-%m-%d %H:%M:%S",
    tz = "America/New_York"
)

# Check timezone and invalid timestamps
#print(attr(merged_data$time_nyc, "tzone"))
#print(sum(is.na(merged_data$time_nyc)))

# Create yesterday's traffic lookup
yesterday_data <- merged_data %>%
    select(borough, time_nyc, mean_speed) %>%
    mutate(time_nyc = time_nyc + 24 * 60 * 60) %>%
    rename(yesterday_traffic = mean_speed)

# Match traffic from 24 hours earlier
merged_data <- merged_data %>%
    left_join(
        yesterday_data,
        by = c("borough", "time_nyc")
    )

# Remove records without yesterday's traffic
merged_data <- merged_data %>%
    filter(!is.na(yesterday_traffic))

# Inspect the new feature
#print(as.data.frame(head(
 #   merged_data %>%
#        select(borough, time_nyc, mean_speed, yesterday_traffic)
#)))

print(dim(merged_data))

# Sort data chronologically
merged_data <- merged_data %>%
    arrange(time_nyc)

# Determine 80/20 split
timestamps <- sort(unique(merged_data$time_nyc))
split_index <- floor(length(timestamps) * 0.8)
cutoff <- timestamps[split_index]

# Training dataset
train_data <- merged_data %>%
    filter(time_nyc <= cutoff)

# Testing dataset
test_data <- merged_data %>%
    filter(time_nyc > cutoff)

# Inspect datasets
print(dim(train_data))
print(dim(test_data))
#print(as.data.frame(head(merged_data)))

# MTA cache is pulled from MySQL by sync_mysql.py --pull-mta.
con <- dbConnect(SQLite(), "data/pipeline.db", flags = SQLITE_RO)
subway <- dbReadTable(con, "mta_model_cache")
dbDisconnect(con)
subway$time_nyc <- as.POSIXct(subway$time_nyc, tz="America/New_York")
subway$total_ridership <- as.numeric(subway$total_ridership)
stopifnot(!anyDuplicated(subway[c("borough", "time_nyc")]))
#print(range(subway$time_nyc))
# Match same local weekday/hour at least 21 days earlier, allowing for weekly publication lag.
# Use local clock keys (UTC here is only a calendar arithmetic representation).
clock_key <- function(x) as.POSIXct(format(x, "%Y-%m-%d %H:%M:%S", tz="America/New_York"), tz="UTC")
add_mta <- function(df) {
    target <- clock_key(df$time_nyc)
    keys <- paste(subway$borough, clock_key(subway$time_nyc))
    df$mta_lag <- NA_real_
    df$mta_age_days <- NA_real_
    for (days in seq(21, 56, by=7)) {
        idx <- match(paste(df$borough, target-days*86400), keys)
        use <- is.na(df$mta_lag) & !is.na(idx)
        df$mta_lag[use] <- subway$total_ridership[idx[use]]
        df$mta_age_days[use] <- days
    }
    df
}
add_calendar <- function(df) {
    df$hour <- factor(format(df$time_nyc, "%H", tz="America/New_York"), levels=sprintf("%02d",0:23))
    df$weekday <- factor(as.POSIXlt(df$time_nyc, tz="America/New_York")$wday, levels=0:6)
    df
}
# Restrict road comparison to common MTA-covered dates and complete predictors.
road_mta <- add_mta(merged_data) %>%
    filter(time_nyc <= max(subway$time_nyc), is.finite(mta_lag))
# Match weather and MTA using unique timestamps
subway_data <- historical_weather %>%
    mutate(
        time_nyc = as.POSIXct(
            time_nyc,
            format = "%Y-%m-%d %H:%M:%S",
            tz = "America/New_York"
        )
    ) %>%
    filter(!is.na(time_nyc)) %>%
    distinct(borough, time_nyc, .keep_all = TRUE) %>%
    inner_join(
        subway,
        by = c("borough", "time_nyc"),
        relationship = "one-to-one"
    ) %>%
    add_mta() %>%
    add_calendar() %>%
    filter(is.finite(mta_lag))

#print(dim(subway_data))
#print(table(subway_data$borough))