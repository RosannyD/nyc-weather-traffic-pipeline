source("src/pipeline/modeling/statistical_analysis.R")

# Convert forecast timestamps
weather$time_nyc <- as.POSIXct(
    weather$time_nyc,
    format = "%Y-%m-%d %H:%M:%S",
    tz = "America/New_York"
)

# Predict road traffic using Model A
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

# Predict road traffic using Model B
forecast_data$predicted_B <- predict(
    model_B,
    newdata = forecast_data
)

# Prepare original forecast results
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

# Display original predictions
print(as.data.frame(forecast_results))

# ==========================================
# MTA FORECASTING
# ==========================================

# Add historical MTA and calendar features
f <- add_calendar(add_mta(forecast_data))

# Initialize prediction columns
f$predicted_C <- NA_real_
f$predicted_ridership <- NA_real_

# Identify valid observations for Model C
required_C <- setdiff(
    all.vars(formula_C),
    "mean_speed"
)

ok_C <- complete.cases(f[, required_C])

# Predict road traffic using Model C
if (any(ok_C)) {
    f$predicted_C[ok_C] <- predict(
        model_C,
        newdata = f[ok_C, ]
    )
}

# Identify valid observations for Model D
required_D <- setdiff(
    all.vars(formula_D),
    "total_ridership"
)

ok_D <- complete.cases(f[, required_D])

# Exclude categorical levels not seen during training
for (column in names(model_D$xlevels)) {
    ok_D <- ok_D &
        f[[column]] %in% model_D$xlevels[[column]]
}

# Predict subway ridership using Model D
if (any(ok_D)) {
    f$predicted_ridership[ok_D] <- pmax(
        0,
        predict(
            model_D,
            newdata = f[ok_D, ]
        )
    )
}

# Prepare integrated forecast results
mta_forecast_results <- f %>%
    select(
        borough,
        time_nyc,
        temp_f,
        precip_3h_in,
        snow_flag,
        yesterday_traffic,
        mta_lag,
        mta_age_days,
        predicted_A,
        predicted_B,
        predicted_C,
        predicted_ridership
    )

# Display integrated predictions
#print("MTA Forecast Results:")
#print(as.data.frame(mta_forecast_results))

# Check unavailable predictions
if (anyNA(f$predicted_C) ||
    anyNA(f$predicted_ridership)) {

    warning(
        "Some MTA forecasts unavailable: check lag and borough coverage"
    )
}

# Check whether forecast weather is outdated
if (any(f$time_nyc <= Sys.time(), na.rm = TRUE)) {
    warning(
        "Forecast weather is stale; refresh before presenting as live"
    )
}

# ==========================================
# SAVE STATISTICAL RESULTS
# ==========================================

# Store original A/B test results
ab_results <- data.frame(
    p_value = ab_test$p.value,
    t_statistic = as.numeric(ab_test$statistic),
    mae_improvement = mae_improvement,
    rmse_improvement = rmse_improvement
)

# Prepare all output tables
outputs <- list(
    prediction_results = prediction_results,
    model_comparison = model_comparison,
    ab_test_results = ab_results,
    forecast_results = forecast_results,

    mta_model_comparison = mta_model_comparison,
    mta_prediction_results = mta_prediction_results,
    mta_test_results = mta_test_results,

    subway_model_comparison = subway_model_comparison,
    subway_prediction_results = subway_prediction_results,
    mta_forecast_results = mta_forecast_results
)

# Connect to SQLite with write access
con <- dbConnect(
    SQLite(),
    "data/pipeline.db"
)

# Save all modeling results within one transaction
tryCatch({

    dbWithTransaction(con, {

        for (name in names(outputs)) {

            df <- outputs[[name]]

            # Format timestamps for SQL
            if ("time_nyc" %in% names(df)) {

                df$time_nyc <- format(
                    df$time_nyc,
                    "%Y-%m-%d %H:%M:%S",
                    tz = "America/New_York"
                )
            }

            # Save table
            dbWriteTable(
                con,
                name,
                df,
                overwrite = TRUE
            )

            print(paste(
                name,
                "-",
                nrow(df),
                "rows saved"
            ))
        }
    })

    # Verify saved tables
   # print(dbListTables(con))

    print("All modeling results saved successfully!")

}, finally = {
    dbDisconnect(con)
})