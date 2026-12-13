import asyncio
import sqlite3

from pathlib import Path
from datetime import datetime

from fastapi import (
    FastAPI,
    WebSocket,
    WebSocketDisconnect,
    HTTPException
)

from pydantic import BaseModel

from backend.pipeline_runner import run_pipeline


app = FastAPI(title="NYC Traffic Forecast API")

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "pipeline.db"

clients = set()

pipeline_lock = asyncio.Lock()


class RefreshRequest(BaseModel):
    start: str | None = None


@app.get("/")
async def home():
    return {"status": "Server is running"}


@app.get("/forecast")
def get_forecast():

    if not DB_PATH.exists():
        raise HTTPException(
            status_code=404,
            detail="Database not found"
        )

    try:

        with sqlite3.connect(
            DB_PATH.as_uri() + "?mode=ro",
            uri=True
        ) as connection:

            connection.row_factory = sqlite3.Row

            rows = connection.execute("""
                SELECT
                    borough,
                    time_nyc,
                    temp_f,
                    precip_3h_in,
                    yesterday_traffic,
                    predicted_A,
                    predicted_B
                FROM forecast_results
                ORDER BY time_nyc, borough
            """).fetchall()

            predictions = [dict(row) for row in rows]

        return {
            "status": "success",
            "total_predictions": len(predictions),
            "predictions": predictions
        }

    except sqlite3.Error as error:

        print(error)

        raise HTTPException(
            status_code=500,
            detail="Unable to retrieve forecast data"
        )


# Broadcast updates to connected clients
async def broadcast(data):

    for client in list(clients):

        try:
            await client.send_json(data)

        except Exception:
            clients.discard(client)


# WebSocket connection
@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):

    await websocket.accept()

    clients.add(websocket)

    try:

        await websocket.send_json({
            "status": "connected",
            "message": "Connected to NYC Traffic Forecast"
        })

        while True:
            await websocket.receive_text()

    except WebSocketDisconnect:
        pass

    finally:
        clients.discard(websocket)


# Manually execute the pipeline
@app.post("/refresh")
async def refresh(request: RefreshRequest = RefreshRequest()):

    start = request.start

    if start:

        try:
            selected = datetime.fromisoformat(start)

            if (
                selected.tzinfo is not None
                or selected.minute != 0
                or selected.second != 0
                or selected.microsecond != 0
            ):
                raise ValueError()

            start = selected.strftime("%Y-%m-%d %H:%M:%S")

        except ValueError:

            raise HTTPException(
                status_code=400,
                detail="Select a valid whole-hour start time."
            )

    if pipeline_lock.locked():

        raise HTTPException(
            status_code=409,
            detail="Pipeline is already running"
        )

    async with pipeline_lock:

        await broadcast({
            "status": "running",
            "message": "Updating traffic predictions"
        })

        try:

            result = await asyncio.to_thread(
                run_pipeline,
                start
            )

            await broadcast(result)

            return result

        except Exception as error:

            message = str(error)

            print(message, flush=True)

            await broadcast({
                "status": "error",
                "message": message
            })

            raise HTTPException(
                status_code=500,
                detail=message
            )