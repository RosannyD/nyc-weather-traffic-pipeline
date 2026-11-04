# import os
# import requests
# import pandas as pd
# from datetime import datetime
# from sodapy import Socrata
# from dotenv import load_dotenv

# load_dotenv()

# OPENWEATHER_API_KEY = os.getenv("OPENWEATHER_API_KEY")
# NYC_APP_TOKEN = os.getenv("NYC_APP_TOKEN")

# #coordinates for Manhanttan
# LATITUDE = 40.7128
# LONGITUDE = -74.0060

# def fetch_weather_data():
#     print("Fetching weather data from OpenWeatherMap...")
#     url = f"https://api.openweathermap.org/data/2.5/weather?lat={LATITUDE}&lon={LONGITUDE}&appid={OPENWEATHER_API_KEY}&units=metric"
#     response = requests.get(url)
#     if response.status_code == 200:
#         data = response.json()
#         weather_record = {
#             "timestamp": datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"),
#             "temperature_celsius": data["main"]["temp"],
#             "feels_like_celsius": data["main"]["feels_like"],
#             "humidity": data["main"]["humidity"],
#             "weather_condition": data["weather"][0]["description"]
#         }
#         print("Successfully fetched weather data.")
#         return pd.DataFrame([weather_record])
#     else:
#         print(f"Error fetching weather data: {response.status_code} - {response.text}")
#         return pd.DataFrame()

# def fetch_traffic_data():
#     print("Fetching traffic data from NYC OpenData...")
#     client = Socrata("data.cityofnewyork.us", NYC_APP_TOKEN if NYC_APP_TOKEN else None)
#     try:
#         results = client.get("i4gi-tjb9", limit=100)
#         traffic_df = pd.DataFrame.from_records(results)
#         print(f"Successfully fetched {len(traffic_df)} traffic records.")
#         return traffic_df
#     except Exception as e:
#         print(f"Error fetching traffic data: {e}")
#         return pd.DataFrame()
#     finally:
#         client.close()

# def main():
#     os.makedirs("data", exist_ok=True)
#     weather_df = fetch_weather_data()
#     traffic_df = fetch_traffic_data()

#     if not weather_df.empty:
#         weather_path = "data/raw_weather.csv"
#         weather_df.to_csv(weather_path, index=False)
#         print(f"Saved weather data to {weather_path}")

#     if not traffic_df.empty:
#         traffic_path = "data/raw_traffic.csv"
#         traffic_df.to_csv(traffic_path, index=False)
#         print(f"Saved traffic data to {traffic_path}")

# if __name__ == "__main__":
#     main()

import os
import requests
import pandas as pd
import sqlite3
from dotenv import load_dotenv

# Load environment variables
load_dotenv()
OPENWEATHER_API_KEY = os.getenv("OPENWEATHER_API_KEY")

def clean_dataframe(df):
    """Convert any columns containing lists or dicts to strings for SQLite compatibility."""
    if df.empty:
        return df
    for col in df.columns:
        df[col] = df[col].apply(lambda x: str(x) if isinstance(x, (list, dict)) else x)
    return df

def fetch_weather():
    print("Fetching OpenWeatherMap data...")
    url = f"https://api.openweathermap.org/data/2.5/weather?lat=40.7128&lon=-74.0060&appid={OPENWEATHER_API_KEY}&units=metric"
    response = requests.get(url)
    if response.status_code == 200:
        df = pd.json_normalize(response.json())
        return clean_dataframe(df)
    else:
        print(f"Error fetching weather: {response.status_code}")
        return pd.DataFrame()

def fetch_traffic():
    print("Fetching NYC Traffic Speeds data...")
    url = "https://data.cityofnewyork.us/resource/i4gi-tjb9.json?$limit=1000"
    response = requests.get(url)
    if response.status_code == 200:
        df = pd.json_normalize(response.json())
        return clean_dataframe(df)
    else:
        print(f"Error fetching traffic data: {response.status_code}")
        return pd.DataFrame()

def fetch_subway():
    print("Fetching MTA Subway Delays data...")
    # Corrected domain: data.ny.gov for the 9zbp-wz3y dataset
    url = "https://data.ny.gov/resource/9zbp-wz3y.json?$limit=1000"
    response = requests.get(url)
    if response.status_code == 200:
        df = pd.json_normalize(response.json())
        return clean_dataframe(df)
    else:
        print(f"Error fetching subway data: {response.status_code}")
        return pd.DataFrame()

def main():
    weather_df = fetch_weather()
    traffic_df = fetch_traffic()
    subway_df = fetch_subway()

    db_path = "data/pipeline.db"
    os.makedirs("data", exist_ok=True)
    
    print(f"\nSaving data to SQLite database at {db_path}...")
    conn = sqlite3.connect(db_path)

    try:
        if not weather_df.empty:
            weather_df.to_sql("weather_raw", conn, if_exists="replace", index=False)
            print(" -> Saved 'weather_raw' table successfully.")
            
        if not traffic_df.empty:
            traffic_df.to_sql("traffic_raw", conn, if_exists="replace", index=False)
            print(" -> Saved 'traffic_raw' table successfully.")
            
        if not subway_df.empty:
            subway_df.to_sql("subway_raw", conn, if_exists="replace", index=False)
            print(" -> Saved 'subway_raw' table successfully.")
            
        print("\n=== PIPELINE EXECUTION COMPLETE ===")
    finally:
        conn.close()

if __name__ == "__main__":
    main()