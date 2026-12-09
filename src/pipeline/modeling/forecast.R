source("src/pipeline/modeling/statistical_analysis.R")

# Convert forecast timestamps
weather$time_nyc <- as.POSIXct(
    weather$time_nyc,
    format = "%Y-%m-%d %H:%M:%S",
    tz = "America/New_York"
)

# Predict future traffic using Model A
weather$predicted_A <- predict(
    model_A,
    newdata = weather
)

# Connect to SQLite
con <- dbConnect(
    SQLite(),
    "data/pipeline.db",
    flags = SQLITE_RO
)

# Retrieve historical traffic
traffic <- dbReadTable(con, "traffic_historical")

dbDisconnect(con)

# Standardize traffic timestamps
traffic <- traffic %>%
    rename(time_nyc = hour)

traffic$time_nyc <- as.POSIXct(
    traffic$time_nyc,
    format = "%Y-%m-%d %H:%M:%S",
    tz = "America/New_York"
)

# Create yesterday's traffic lookup
yesterday_traffic <- traffic %>%
    select(borough, time_nyc, mean_speed) %>%
    mutate(time_nyc = time_nyc + 24 * 60 * 60) %>%
    rename(yesterday_traffic = mean_speed)

# Merge forecast weather with yesterday's traffic
forecast_data <- weather %>%
    left_join(
        yesterday_traffic,
        by = c("borough", "time_nyc"),
        relationship = "one-to-one"
    )

# Predict future traffic using Model B
forecast_data$predicted_B <- predict(
    model_B,
    newdata = forecast_data
)

# Prepare forecast results
forecast_results <- forecast_data %>%
    select(
        borough,
        time_nyc,
        temp_f,
        precip_3h_in,
        snow_flag,
        yesterday_traffic,
        predicted_A,
        predicted_B
    )

# Display predictions
print(as.data.frame(forecast_results))

# Connect to SQLite with write access
con <- dbConnect(SQLite(), "data/pipeline.db")

# Format timestamps for SQL
prediction_results$time_nyc <- format(
    prediction_results$time_nyc, "%Y-%m-%d %H:%M:%S"
)

forecast_results$time_nyc <- format(
    forecast_results$time_nyc, "%Y-%m-%d %H:%M:%S"
)

# Store A/B test results
ab_results <- data.frame(
    p_value = ab_test$p.value,
    t_statistic = as.numeric(ab_test$statistic),
    mae_improvement = mae_improvement,
    rmse_improvement = rmse_improvement
)

# Save modeling results
dbWithTransaction(con, {
    dbWriteTable(con, "prediction_results",
                 prediction_results, overwrite = TRUE)

    dbWriteTable(con, "model_comparison",
                 model_comparison, overwrite = TRUE)

    dbWriteTable(con, "ab_test_results",
                 ab_results, overwrite = TRUE)

    dbWriteTable(con, "forecast_results",
                 forecast_results, overwrite = TRUE)
})

# Verify saved tables
print(dbListTables(con))

dbDisconnect(con)

print("Modeling results saved successfully!")