# NYC Weather & Traffic Modeling

This component predicts hourly traffic speeds across all five NYC boroughs using historical weather and traffic data. Model A uses weather only; Model B adds traffic speed from 24 hours earlier.

## Requirements

- Git and Docker Desktop (running)
- A populated SQLite database at `data/pipeline.db` containing `traffic_historical`, `weather_historical`, and `weather_6h_features`.
- Run all commands from the repository root.

## 1. Get the code

```powershell
git clone https://github.com/RosannyD/nyc-weather-traffic-pipeline.git
cd nyc-weather-traffic-pipeline
git fetch origin
git switch feature/traffic-modeling
```

The branch must already have been pushed. If you already cloned the repository, fetch and switch branches instead of cloning again.

## 2. Prepare the database

Place the populated `pipeline.db` in the `data/` directory. Obtain a database snapshot from the team or run the project's API collection scripts to populate it. The traffic collector is `refresh_traffic.py`; it does not populate weather tables. Stop any active database writers before running the modeling pipeline. Do not commit credentials or the local database.

## 3. Build and run with Docker (Windows PowerShell)

```powershell
docker build -t traffic-modeling -f src/pipeline/modeling/DockerFile .
docker run --rm -v "${PWD}/data:/app/data" traffic-modeling
```

The mounted directory allows the container to read the database and save results back to your computer. The Dockerfile should execute `forecast.R` as its default command.

Expected final message:

```text
[1] "Modeling results saved successfully!"
```

## 4. Alternative: Run locally with R

Install R and run the following from an R session opened in the repository root:

```r
install.packages(c("DBI", "RSQLite", "dplyr", "lubridate", "rsample"))
source("src/pipeline/modeling/forecast.R")
```

## Pipeline structure

| File | Purpose |
| --- | --- |
| `refresh_traffic.py` | Collects and aggregates historical traffic data into SQLite |
| `src/pipeline/modeling/data_preparation.R` | Joins weather and traffic, creates lag features, splits data chronologically (80/20) |
| `src/pipeline/modeling/statistical_analysis.R` | Trains and evaluates both linear regression models and runs a paired t-test on daily absolute errors |
| `src/pipeline/modeling/forecast.R` | Generates forecasts and saves modeling results |
| `src/pipeline/modeling/DockerFile` | Builds the reproducible R environment |

## SQLite output tables

| Table | Contents |
| --- | --- |
| `prediction_results` | Actual and predicted test-set speeds and absolute errors |
| `model_comparison` | MAE, RMSE and R-squared for both models |
| `ab_test_results` | P-value, t-statistic and percentage error reductions |
| `forecast_results` | Forecast speeds for all five boroughs |

These four tables are replaced on each successful run. Historical input tables are preserved. Tableau Desktop can use these tables through a compatible SQLite ODBC driver; that connection has not yet been verified.

## Latest tested results

Docker run with 44,314 modeling records (35,436 training; 8,878 testing).

| Metric | Model A | Model B |
| --- | ---: | ---: |
| MAE (mph) | 8.29 | 3.57 |
| RMSE (mph) | 10.17 | 4.92 |
| Test R-squared | 0.0856 | 0.7855 |

Model B reduced MAE by 56.88% and RMSE by 51.57%. The paired t-test reported p < 2.2e-16 (75 paired days), under its assumptions. Daily errors may be temporally correlated. These results evaluate historical predictions using observed weather, not independently verified live six-hour forecast accuracy.

## Troubleshooting

- **Missing SQLite table:** populate the required input tables before running Docker.
- **Model B returns NA:** collect traffic for exactly 24 hours before each forecast target timestamp.
- **Outdated forecast:** refresh `weather_6h_features` using the project's weather API pipeline and rerun the model. The last tested forecast was for December 7, 2026 at 1 AM NYC time, not a current forecast.
- **Database locked:** stop other database writers and retry.
- **Docker connection error:** start Docker Desktop and retry.

TiDB is not required for this SQLite-based modeling workflow. Keep `.env` private and out of Git.