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
#summary(model_A)
#summary(model_B)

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

#print(head(prediction_results))


# Compare A/B/C on identical observations and chronological split.
formula_C <- update(formula_B, . ~ . + mta_lag)
formula_D <- update(formula_A, total_ridership ~ . + mta_lag + borough + hour + weekday)
# Remove incomplete or non-finite numeric predictors before splitting.
clean_model <- function(df, formula) {
    cols <- all.vars(formula)
    keep <- complete.cases(df[,cols])
    for (col in cols) if (is.numeric(df[[col]])) keep <- keep & is.finite(df[[col]])
    df[keep,]
}
split_time <- function(df) {
    times <- sort(unique(df$time_nyc))
    stopifnot(length(times)>10)
    cut <- times[floor(length(times)*0.8)]
    list(train=df[df$time_nyc<=cut,], test=df[df$time_nyc>cut,])
}
road <- split_time(clean_model(road_mta, formula_C))
models <- list(lm(formula_A,road$train),lm(formula_B,road$train),lm(formula_C,road$train))
model_C <- models[[3]]
metric <- function(actual,pred,name) {
    stopifnot(all(is.finite(pred)),sum((actual-mean(actual))^2)>0)
    data.frame(Model=name,MAE=mean(abs(actual-pred)),RMSE=sqrt(mean((actual-pred)^2)),R_squared=1-sum((actual-pred)^2)/sum((actual-mean(actual))^2))
}
p <- lapply(models,predict,newdata=road$test)
a <- road$test$mean_speed
mta_model_comparison <- do.call(rbind,lapply(1:3,function(i) metric(a,p[[i]],paste("Model",LETTERS[i]))))
mta_prediction_results <- data.frame(borough=road$test$borough,time_nyc=road$test$time_nyc,actual_speed=a,predicted_A=p[[1]],predicted_B=p[[2]],predicted_C=p[[3]],absolute_error_A=abs(a-p[[1]]),absolute_error_B=abs(a-p[[2]]),absolute_error_C=abs(a-p[[3]]),mta_lag=road$test$mta_lag,mta_age_days=road$test$mta_age_days)
daily <- mta_prediction_results %>% mutate(date=as.Date(time_nyc,tz="America/New_York")) %>% group_by(date) %>% summarise(A=mean(absolute_error_A),B=mean(absolute_error_B),C=mean(absolute_error_C),.groups="drop")
compare <- function(x,y,label) {
    tt <- t.test(x,y,paired=TRUE)
    data.frame(comparison=label,p_value=tt$p.value,t_statistic=as.numeric(tt$statistic),days=length(x))
}
mta_test_results <- rbind(compare(daily$A,daily$B,"A vs B"),compare(daily$B,daily$C,"B vs C"))
# Separate subway demand regression and historical baseline.
s <- split_time(clean_model(subway_data,formula_D))
model_D <- lm(formula_D,s$train)
sp <- pmax(0,predict(model_D,newdata=s$test))
sa <- s$test$total_ridership
subway_model_comparison <- rbind(metric(sa,s$test$mta_lag,"Historical baseline"),metric(sa,sp,"Model D"))
subway_prediction_results <- data.frame(borough=s$test$borough,time_nyc=s$test$time_nyc,actual_ridership=sa,predicted_ridership=sp,historical_baseline=s$test$mta_lag,mta_age_days=s$test$mta_age_days)
#print(mta_model_comparison)
#print(mta_test_results)
#print(subway_model_comparison)


