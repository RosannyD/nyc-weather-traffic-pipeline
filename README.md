# nyc-weather-traffic-pipeline
End-to-end data science pipeline analyzing freezing temperature impact on Manhattan traffic congestion.

1. `Fetch_API.ipynb` fetches the data through API and converts them into csv and is stored into `data/raw`
2. `Clean_Data.ipynb` cleans the dataset and stores them into the `data/processed` files
3. Use `Display_Data.ipynb` to check the structure/preview of the data set 

`refresh_traffic.py` does the 3 above steps and stores into (refreshes datasets below everytime it is ran):
1. `data/processed/nyc_traffic_latest_clean.csv` ->  12 hours ago's dataset on speed (different areas with borough details)
2. `data/processed/nyc_traffic_latest_hourly_by_borough.csv` -> 12 hours ago's dataset on average speed of different boroughs
3. `data/processed/nyc_traffic_latest_hourly.csv`  -> 12 hours ago's avg of all boroughs combined

