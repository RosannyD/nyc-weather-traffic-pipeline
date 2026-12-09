# Load prepared training and testing datasets
source("src/pipeline/modeling/data_preparation.R")

formula_A <- mean_speed ~ temp_f +
    feels_like_f +
    humidity_pct +
    clouds_pct +
    wind_speed_mph +
    wind_gust_mph +
    precip_3h_in +
    high_precip_flag +
    high_wind_flag +
    freezing_flag +
    snow_flag

# Model B: Weather + yesterday's traffic
formula_B <- update(formula_A, . ~ . + yesterday_traffic)

# Train Model A
model_A <- lm(formula_A, data = train_data)

# Train Model B
model_B <- lm(formula_B, data = train_data)

# Display statistical results
# PLACEHOLDER: merged_data will contain weather and traffic
summary(model_A)
summary(model_B)

# Predict traffic speed on unseen data
pred_A <- predict(model_A, newdata = test_data)
pred_B <- predict(model_B, newdata = test_data)

# Actual traffic speeds for comparison
actual <- test_data$mean_speed

# Calculate prediction errors
error_A <- actual - pred_A
error_B <- actual - pred_B

# Mean Absolute Error
mae_A <- mean(abs(error_A))
mae_B <- mean(abs(error_B))

# Root Mean Squared Error
rmse_A <- sqrt(mean(error_A^2))
rmse_B <- sqrt(mean(error_B^2))

# Total sum of squares
sst <- sum((actual - mean(actual))^2)

# Test dataset R-squared
r2_A <- 1 - sum(error_A^2) / sst
r2_B <- 1 - sum(error_B^2) / sst

# Create model comparison dataframe
model_comparison <- data.frame(
    Model = c("Model A", "Model B"),
    MAE = c(mae_A, mae_B),
    RMSE = c(rmse_A, rmse_B),
    R_squared = c(r2_A, r2_B)
)

print(model_comparison)

# Percentage reduction in prediction errors
mae_improvement <- ((mae_A - mae_B) / mae_A) * 100
rmse_improvement <- ((rmse_A - rmse_B) / rmse_A) * 100

print(mae_improvement)
print(rmse_improvement)

# Calculate daily prediction errors
daily_errors <- data.frame(
    date = as.Date(test_data$time_nyc, tz = "America/New_York"),
    error_A = abs(error_A),
    error_B = abs(error_B)
) %>%
    group_by(date) %>%
    summarise(
        error_A = mean(error_A),
        error_B = mean(error_B),
        .groups = "drop"
    )

# Perform paired t-test
ab_test <- t.test(
    daily_errors$error_A,
    daily_errors$error_B,
    paired = TRUE
)

print(ab_test)

# Display statistical significance
if (ab_test$p.value < 0.05) {
    print("Statistically significant difference")
} else {
    print("No statistically significant difference detected")
}

# Store actual and predicted traffic speeds
prediction_results <- data.frame(
    borough = test_data$borough,
    time_nyc = test_data$time_nyc,
    actual_speed = actual,
    predicted_A = pred_A,
    predicted_B = pred_B,
    absolute_error_A = abs(error_A),
    absolute_error_B = abs(error_B)
)

print(head(prediction_results))


