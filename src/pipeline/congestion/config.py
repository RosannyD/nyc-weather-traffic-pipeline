"""Shared configuration for the NYC congestion-change forecaster."""

HORIZON_H = 6
ROUTE_NAME = "Jamaica, Queens -> Midtown Manhattan"

DATA_START = "2022-01-01 00:00"
DATA_END = "2025-12-31 23:00"
TRAIN_END = "2024-12-31 23:00"   # 3 years train, full year 2025 held out for testing

# One corridor, three ways to travel it. The numeric values below only drive the
# synthetic data generator (data.py); the model itself never reads them.
MODES = {
    "car": {
        "label": "Car (LIE / Queens-Midtown Tunnel)", "short": "Driving",
        "base_min": 38.0, "rush": 0.60, "snow": 0.050, "snow_depth": 0.020, "rain": 0.012,
        "noise": 0.030, "incident_p": 0.012, "incident_size": 1.0, "dem_drop": 0.10,
    },
    "subway": {
        "label": "Subway (E train, Jamaica Center -> 42 St)", "short": "The subway (E train)",
        "base_min": 42.0, "rush": 0.15, "snow": 0.012, "snow_depth": 0.004, "rain": 0.004,
        "noise": 0.025, "incident_p": 0.010, "incident_size": 0.8, "dem_drop": 0.08,
    },
    "lirr": {
        "label": "LIRR (Jamaica -> Penn Station)", "short": "The LIRR",
        "base_min": 22.0, "rush": 0.05, "snow": 0.030, "snow_depth": 0.008, "rain": 0.006,
        "noise": 0.020, "incident_p": 0.008, "incident_size": 0.6, "dem_drop": 0.12,
    },
}
