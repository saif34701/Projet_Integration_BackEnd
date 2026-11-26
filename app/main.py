from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .db import close_database, database
from .routes_admin import router as admin_router
from .routes_auth import router as auth_router
from .routes_profile import router as profile_router
from .routes_network import router as network_router
from .routes_driver import router as driver_router
from .routes_trips import router as trips_router
from .routes_payments import router as payments_router
from .routes_platform import router as platform_router
from .routes_network_admin import router as network_admin_router
from .routes_fleet import router as fleet_router
from .routes_rides import router as rides_router
from .routes_shuttle import router as shuttle_router
from .routes_statistics import router as statistics_router
from .notifications import router as notifications_router


@asynccontextmanager
async def lifespan(_: FastAPI):
    await database.users.create_index("email", unique=True)
    await database.rides.create_index([("status", 1), ("departure_at", 1)])
    await database.reservations.create_index([("ride_id", 1), ("status", 1)])
    await database.positions.create_index([("service_id", 1), ("recorded_at", -1)])
    await database.notifications.create_index([("user_id", 1), ("created_at", -1)])
    yield
    await close_database()


app = FastAPI(title="COVOIT'ALL API", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(auth_router)
app.include_router(profile_router)
app.include_router(admin_router)
app.include_router(network_router)
app.include_router(driver_router)
app.include_router(trips_router)
app.include_router(payments_router)
app.include_router(platform_router)
app.include_router(network_admin_router)
app.include_router(fleet_router)
app.include_router(rides_router)
app.include_router(shuttle_router)
app.include_router(statistics_router)
app.include_router(notifications_router)


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
