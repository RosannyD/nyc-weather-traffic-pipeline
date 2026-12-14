# NYC Weather & Traffic Forecasting Pipeline

**CSC 46000 – Data Science |  Team 3504**

## Project Overview

This project implements an end-to-end data science pipeline to investigate the relationship between weather conditions and transportation patterns across the five boroughs of New York City. It combines historical weather and traffic observations to generate six-hour traffic speed predictions and presents analytical results through an interactive web application and Tableau dashboards.

## Project Demo and Dashboards

| Resource | Link |
|---|---|
| YouTube demonstration | https://youtu.be/OFwSsz3_Os0?si=1DR3l_iDdLQ6R1IC |
| Six-hour traffic forecast | https://us-east-1.online.tableau.com/t/nurulhuda93-9hlx4e6b/views/NYCTrafficForecasts/Six-Hourforecast |
| A/B model comparison | [View dashboard](YOUR_AB_TESTING_URL) |
| Rainfall analysis | https://us-east-1.online.tableau.com/t/nurulhuda93-9hlx4e6b/views/ImpactofRainonNYCTraffic/ImpactofRainfallonNYCTransportation_ |https://us-east-1.online.tableau.com/t/nurulhuda93-9hlx4e6b/views/NYCTrafficABtesting/ABTestingNYCTrafficPrediction|
| Snowfall analysis | https://us-east-1.online.tableau.com/t/nurulhuda93-9hlx4e6b/views/ImpactofRainonNYCTraffic/Dashboard1 |

## System Architecture

```mermaid
flowchart TD
    A[Open-Meteo API] --> D[Python ETL]
    B[NYC Open Data API] --> D
    C[MTA Data] --> D
    D --> E[(SQLite)]
    E --> F[R Data Preparation]
    F --> G[Regression Models and Statistical Analysis]
    G --> H[Six-Hour Traffic Forecast]
    H --> E
    E --> I[FastAPI Backend]
    I --> J[React Frontend]
    E --> K[MySQL Synchronization]
    K --> L[(TiDB Cloud)]
    L --> M[Tableau Dashboards]
```

Docker Compose manages the backend, frontend and background traffic collection services. WebSockets communicate pipeline status updates to the frontend.

## Data Sources

| Source | Purpose |
|---|---|
| [Open-Meteo](https://open-meteo.com/) | Historical and hourly weather data |
| [NYC Open Data](https://opendata.cityofnewyork.us/) | Traffic speed and travel time observations |
| [MTA](https://www.mta.info/) | Subway ridership analysis |

The project covers Manhattan, Brooklyn, Queens, the Bronx and Staten Island. The demonstration dataset includes approximately 219,120 historical hourly weather records and 46,440 processed traffic records. Record counts may change as data is refreshed.

## ETL and Feature Engineering

- Extract weather, traffic and subway ridership data from external sources.
- Clean invalid observations and aggregate traffic data by borough and hour.
- Join weather and traffic observations by borough and timestamp.
- Generate additional predictors, including traffic speed from 24 hours earlier.
- Store processed data and modeling results in SQLite and synchronize analytical tables with TiDB Cloud for Tableau.

The modeling dataset used in the demonstration contains 44,314 observations and 20 columns. A chronological 80/20 training and testing split preserves temporal ordering.

## Machine Learning and A/B Model Comparison

Two multiple linear regression models are evaluated on held-out historical observations:

- **Model A:** Weather predictors only.
- **Model B:** Weather predictors and traffic speed from the previous day.

| Evaluation metric | Model A | Model B | Improvement |
|---|---:|---:|---:|
| Mean Absolute Error (MAE) | 8.29 mph | 3.57 mph | 56.9% reduction |
| Root Mean Squared Error (RMSE) | 10.17 mph | 4.92 mph | 51.6% reduction |
| R² | 0.0856 | 0.7855 | +0.6999 |

A paired t-test on daily model errors produced a p-value below 2.2 × 10⁻¹⁶, providing evidence of improved predictive performance for Model B on the evaluated dataset. This is a comparison of predictive models, not a randomized experiment.

## Interactive Visualizations

### Web Application

- Six-hour traffic speed predictions across all five boroughs.
- Interactive charts and historical demonstration date selection.
- Pipeline execution controls and real-time status updates through WebSockets.

### Tableau Dashboards

- **Traffic Forecast:** Hourly predicted traffic speeds by borough.
- **A/B Testing:** Model performance metrics and actual versus predicted traffic speeds.
- **Rainfall Analysis:** Traffic speed and subway ridership patterns during rainy conditions.
- **Snowfall Analysis:** Transportation patterns during snowy and non-snowy conditions.

## Technology Stack

| Category | Technologies |
|---|---|
| Data extraction and processing | Python, R |
| Statistical modeling | Multiple linear regression, paired t-test |
| Databases | SQLite, TiDB Cloud (MySQL-compatible) |
| Backend | FastAPI, WebSockets |
| Frontend | React, Recharts |
| Business intelligence | Tableau |
| Containerization | Docker, Docker Compose |
| Version control | Git, GitHub |

## Getting Started

### Prerequisites

- Git
- Docker Desktop with Docker Compose
- Required environment variables and database credentials for external services
- Access to the historical datasets or the ability to retrieve them through the pipeline

### Clone and Start the Application

```bash
git clone https://github.com/RosannyD/nyc-weather-traffic-pipeline.git
cd nyc-weather-traffic-pipeline
git switch feature/traffic-modeling
docker compose up -d --build
```

Configure the required environment variables before running the pipeline. Do not commit credentials or API keys to GitHub.

### Run the Data Pipeline

Run the following commands from the repository root after the historical weather data has been populated.

**1. Refresh traffic data**

```bash
docker compose exec backend python refresh_traffic.py
```

**2. Retrieve hourly weather data for a historical demonstration period**

```bash
docker compose exec backend python src/pipeline/fetch_hourly_forecast.py --start "2026-12-10 07:00:00"
```

**3. Prepare the modeling dataset**

```bash
docker compose exec backend Rscript src/pipeline/modeling/data_preparation.R
```

**4. Train and evaluate the regression models**

```bash
docker compose exec backend Rscript src/pipeline/modeling/statistical_analysis.R
```

**5. Generate six-hour traffic predictions**

```bash
docker compose exec backend Rscript src/pipeline/modeling/forecast.R
```

**6. Synchronize analytical tables with TiDB Cloud**

```bash
docker compose exec backend python src/pipeline/modeling/sync_mysql.py
```

### Access the Web Application

Open [http://localhost:5173](http://localhost:5173) in your browser.

Check container status:

```bash
docker compose ps
```

Stop the application:

```bash
docker compose down
```

## Key Findings

- Including yesterday's traffic speed substantially improves traffic prediction accuracy compared with weather-only predictors.
- Average traffic speeds are lower during rainy conditions across all five boroughs in the analyzed data.
- Queens shows the largest observed percentage decrease in average traffic speed during rainfall, approximately 7.61%.

These findings support incorporating historical traffic patterns alongside weather information when developing transportation forecasting systems.

## Limitations and Future Improvements

- Traffic API availability and missing observations can affect prediction coverage.
- The historical demonstration uses observed weather conditions rather than an archived real-time weather forecast.
- Observational weather comparisons do not establish causality.
- Future work could evaluate nonlinear models, incorporate additional traffic predictors and expand prospective forecasting validation.

## Academic Context

Developed by Team 3504 

