import os
import requests
import pandas as pd
from datetime import datetime
from sodapy import Socrata
from dotenv import load_dotenv

load_dotenv()

OPENWEATHER_API_KEY = os.getenv("OPENWEATHER_API_KEY")
NYC_APP_TOKEN = os.getenv("NYC_APP_TOKEN")

LATITUDE = 40.7128
LONGITUDE = -74.0060

def fetch_weather_data():
    print("Fetching weather data from OpenWeatherMap...")
    url = f"https://api.openweathermap.org/data/2.5/weather?lat={LATITUDE}&lon={LONGITUDE}&appid={OPENWEATHER_API_KEY}&units=metric"
    response = requests.get(url)
    if response.status_code == 200:
        data = response.json()
        weather_record = {
            "timestamp": datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"),
            "temperature_celsius": data["main"]["temp"],
            "feels_like_celsius": data["main"]["feels_like"],
            "humidity": data["main"]["humidity"],
            "weather_condition": data["weather"][0]["description"]
        }
        print("Successfully fetched weather data.")
        return pd.DataFrame([weather_record])
    else:
        print(f"Error fetching weather data: {response.status_code} - {response.text}")
        return pd.DataFrame()

def fetch_traffic_data():
    print("Fetching traffic data from NYC OpenData...")
    client = Socrata("data.cityofnewyork.us", NYC_APP_TOKEN if NYC_APP_TOKEN else None)
    try:
        results = client.get("i4gi-tjb9", limit=100)
        traffic_df = pd.DataFrame.from_records(results)
        print(f"Successfully fetched {len(traffic_df)} traffic records.")
        return traffic_df
    except Exception as e:
        print(f"Error fetching traffic data: {e}")
        return pd.DataFrame()
    finally:
        client.close()

def main():
    os.makedirs("data", exist_ok=True)
    weather_df = fetch_weather_data()
    traffic_df = fetch_traffic_data()

    if not weather_df.empty:
        weather_path = "data/raw_weather.csv"
        weather_df.to_csv(weather_path, index=False)
        print(f"Saved weather data to {weather_path}")

    if not traffic_df.empty:
        traffic_path = "data/raw_traffic.csv"
        traffic_df.to_csv(traffic_path, index=False)
        print(f"Saved traffic data to {traffic_path}")

if __name__ == "__main__":
    main()