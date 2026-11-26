"""Gestion du réseau de navettes (US 4), consultation détaillée (US 6) et suivi en temps réel (US 22)."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pymongo import ReturnDocument

from .db import database
from .dependencies import admin_user, current_user
from .geo import haversine_km, minutes_for_distance
from .models import Line, LineCreate, LineDetail, Stop, StopCreate
from .serializers import entity_response

router = APIRouter(prefix="/api/network", tags=["Réseau public"])

DAY_NAMES = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"]
LIVE_POSITION_MAX_AGE = timedelta(minutes=3)
STOP_REACHED_KM = 0.15


@router.post("/stops", response_model=Stop, status_code=status.HTTP_201_CREATED)
async def create_stop(data: StopCreate, _: dict = Depends(admin_user)) -> dict:
    document = {"_id": str(uuid4()), **data.model_dump()}
    await database.stops.insert_one(document)
    return entity_response(document)


@router.put("/stops/{stop_id}", response_model=Stop)
async def update_stop(stop_id: str, data: StopCreate, _: dict = Depends(admin_user)) -> dict:
    result = await database.stops.find_one_and_update(
        {"_id": stop_id}, {"$set": data.model_dump()}, return_document=ReturnDocument.AFTER
    )
    if not result:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Arrêt introuvable")
    return entity_response(result)


@router.delete("/stops/{stop_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_stop(stop_id: str, _: dict = Depends(admin_user)) -> None:
    lines_using_stop = await database.lines.count_documents({"stop_ids": stop_id})
    if lines_using_stop:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cet arrêt est desservi par {lines_using_stop} ligne(s). Retirez-le des lignes avant de le supprimer.",
        )
    result = await database.stops.delete_one({"_id": stop_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Arrêt introuvable")


async def validate_line(data: LineCreate, line_id: str | None = None) -> None:
    if len(data.stop_ids) < 2:
        raise HTTPException(status_code=400, detail="Une ligne doit desservir au moins deux arrêts")
    if len(set(data.stop_ids)) != len(data.stop_ids):
        raise HTTPException(status_code=400, detail="Un arrêt ne peut apparaître qu'une seule fois sur la ligne")
    found = await database.stops.count_documents({"_id": {"$in": data.stop_ids}})
    if found != len(data.stop_ids):
        raise HTTPException(status_code=400, detail="Un ou plusieurs arrêts sélectionnés n'existent pas")
    duplicate = await database.lines.find_one({"code": data.code.strip(), "_id": {"$ne": line_id}})
    if duplicate:
        raise HTTPException(status_code=409, detail="Ce code de ligne est déjà utilisé")


def line_document(data: LineCreate) -> dict:
    return {**data.model_dump(), "code": data.code.strip(), "name": data.name.strip()}


@router.post("/lines", response_model=Line, status_code=status.HTTP_201_CREATED)
async def create_line(data: LineCreate, _: dict = Depends(admin_user)) -> dict:
    await validate_line(data)
    document = {"_id": str(uuid4()), **line_document(data)}
    await database.lines.insert_one(document)
    return entity_response(document)


@router.put("/lines/{line_id}", response_model=Line)
async def update_line(line_id: str, data: LineCreate, _: dict = Depends(admin_user)) -> dict:
    await validate_line(data, line_id)
    result = await database.lines.find_one_and_update(
        {"_id": line_id}, {"$set": line_document(data)}, return_document=ReturnDocument.AFTER
    )
    if not result:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ligne introuvable")
    return entity_response(result)


@router.delete("/lines/{line_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_line(line_id: str, _: dict = Depends(admin_user)) -> None:
    if await database.services.find_one({"line_id": line_id, "status": "active"}):
        raise HTTPException(status_code=409, detail="Une navette est en service sur cette ligne")
    result = await database.lines.delete_one({"_id": line_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ligne introuvable")
    await database.schedules.delete_many({"line_id": line_id})
    await database.assignments.delete_many({"line_id": line_id})
    await database.line_followers.delete_many({"line_id": line_id})


async def ordered_stops(line: dict) -> list[dict]:
    stops = await database.stops.find({"_id": {"$in": line.get("stop_ids", [])}}).to_list(length=500)
    by_id = {stop["_id"]: stop for stop in stops}
    return [entity_response(dict(by_id[stop_id])) for stop_id in line.get("stop_ids", []) if stop_id in by_id]


@router.get("/lines/{line_id}", response_model=LineDetail)
async def get_line(line_id: str) -> dict:
    line = await database.lines.find_one({"_id": line_id})
    if not line:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ligne introuvable")
    schedules = await database.schedules.find({"line_id": line_id}).sort("departure_time", 1).to_list(length=200)
    response = entity_response(line)
    response["stops"] = await ordered_stops(line)
    response["schedules"] = [entity_response(item) for item in schedules]
    return response


@router.get("/stops/nearby")
async def nearby_stops(
    latitude: float = Query(ge=-90, le=90),
    longitude: float = Query(ge=-180, le=180),
    limit: int = Query(default=5, ge=1, le=50),
) -> list[dict]:
    stops = await database.stops.find().to_list(length=1000)
    lines = await database.lines.find().to_list(length=500)
    result = []
    for stop in stops:
        item = entity_response(stop)
        item["distance_km"] = round(haversine_km(latitude, longitude, stop["latitude"], stop["longitude"]), 2)
        item["walking_minutes"] = round(item["distance_km"] / 5 * 60)
        item["lines"] = [
            {"id": line["_id"], "code": line["code"], "name": line["name"]}
            for line in lines if item["id"] in line.get("stop_ids", [])
        ]
        result.append(item)
    return sorted(result, key=lambda item: item["distance_km"])[:limit]


def next_theoretical_departure(schedules: list[dict], now: datetime) -> dict | None:
    """Prochain départ théorique à partir des fiches horaires (jours en français)."""
    for offset in range(8):
        day = now + timedelta(days=offset)
        day_name = DAY_NAMES[day.weekday()]
        candidates = sorted(
            item["departure_time"] for item in schedules
            if day_name.lower() in [d.strip().lower() for d in item.get("days", [])]
            and (offset > 0 or item["departure_time"] > now.strftime("%H:%M"))
        )
        if candidates:
            return {"day": day_name, "departure_time": candidates[0], "in_days": offset}
    return None


def as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def progress_index(position: dict, stops: list[dict]) -> int:
    """Index du prochain arrêt à desservir, déduit de l'arrêt le plus proche de la navette."""
    distances = [haversine_km(position["latitude"], position["longitude"], s["latitude"], s["longitude"]) for s in stops]
    nearest = min(range(len(stops)), key=distances.__getitem__)
    return nearest + 1 if distances[nearest] <= STOP_REACHED_KM else nearest


async def line_live_status(line_id: str) -> dict:
    line = await database.lines.find_one({"_id": line_id})
    if not line:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ligne introuvable")
    stops = await ordered_stops(line)
    schedules = await database.schedules.find({"line_id": line_id}).to_list(length=200)
    service = await database.services.find_one({"line_id": line_id, "status": "active"}, sort=[("started_at", -1)])
    live = {
        "line_id": line_id,
        "line_name": line["name"],
        "line_code": line["code"],
        "active": False,
        "service_id": None,
        "position": None,
        "position_stale": False,
        "delay_minutes": 0,
        "vehicle": None,
        "next_stop": None,
        "stops": [{**stop, "eta_minutes": None, "passed": False} for stop in stops],
        "next_departure": next_theoretical_departure(schedules, datetime.now()),
        "incidents": [],
    }
    if not service:
        return live
    vehicle = await database.vehicles.find_one({"_id": service.get("vehicle_id")})
    incidents = await database.incidents.find({"service_id": service["_id"]}).sort("created_at", -1).to_list(length=20)
    delay = service.get("delay_minutes", 0)
    live.update({
        "active": True,
        "service_id": service["_id"],
        "delay_minutes": delay,
        "vehicle": {"model": vehicle["model"], "registration": vehicle["registration"], "capacity": vehicle["capacity"]} if vehicle else None,
        "incidents": [
            {"type": item["type"], "description": item.get("description", ""), "delay_minutes": item["delay_minutes"], "created_at": item["created_at"]}
            for item in incidents
        ],
    })
    position = service.get("last_position")
    if not position or not stops:
        return live
    recorded_at = as_utc(position["recorded_at"])
    live["position"] = {"latitude": position["latitude"], "longitude": position["longitude"], "recorded_at": recorded_at}
    live["position_stale"] = datetime.now(timezone.utc) - recorded_at > LIVE_POSITION_MAX_AGE
    next_index = progress_index(position, stops)
    cumulative = 0.0
    previous = (position["latitude"], position["longitude"])
    for index, stop in enumerate(live["stops"]):
        if index < next_index:
            stop["passed"] = True
            continue
        cumulative += haversine_km(previous[0], previous[1], stop["latitude"], stop["longitude"])
        previous = (stop["latitude"], stop["longitude"])
        stop["eta_minutes"] = round(minutes_for_distance(cumulative) + delay)
    live["next_stop"] = live["stops"][next_index]["name"] if next_index < len(stops) else None
    return live


@router.get("/lines/{line_id}/live")
async def live_line(line_id: str, _: dict = Depends(current_user)) -> dict:
    return await line_live_status(line_id)


@router.get("/followed-lines")
async def followed_lines(user: dict = Depends(current_user)) -> list[str]:
    items = await database.line_followers.find({"user_id": user["_id"]}).to_list(length=200)
    return [item["line_id"] for item in items]


@router.post("/lines/{line_id}/follow", status_code=status.HTTP_204_NO_CONTENT)
async def follow_line(line_id: str, user: dict = Depends(current_user)) -> None:
    if not await database.lines.find_one({"_id": line_id}):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ligne introuvable")
    await database.line_followers.update_one(
        {"_id": f"{user['_id']}:{line_id}"},
        {"$set": {"user_id": user["_id"], "line_id": line_id, "followed_at": datetime.now(timezone.utc)}},
        upsert=True,
    )


@router.delete("/lines/{line_id}/follow", status_code=status.HTTP_204_NO_CONTENT)
async def unfollow_line(line_id: str, user: dict = Depends(current_user)) -> None:
    await database.line_followers.delete_one({"_id": f"{user['_id']}:{line_id}"})
