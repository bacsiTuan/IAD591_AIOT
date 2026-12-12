import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import models  # noqa: F401  (registers tables on Base.metadata)
from app.config import get_settings
from app.database import ensure_schema
from app.routers import alerts, cameras, curbside, dashboard, experiments, history, layouts, parking, subscriptions
from app.services.cameras import camera_hub
from app.services.device_control import device_runtime

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    ensure_schema()
    device_runtime.start()
    try:
        yield
    finally:
        await device_runtime.close()
        await camera_hub.close()


app = FastAPI(title="Smart Parking Garage API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origin_list,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(parking.router)
app.include_router(dashboard.router)
app.include_router(history.router)
app.include_router(experiments.router)
app.include_router(alerts.router)
app.include_router(subscriptions.router)
app.include_router(cameras.router)
app.include_router(layouts.router)
app.include_router(curbside.router)
