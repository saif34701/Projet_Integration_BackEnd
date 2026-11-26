"""Service des chauffeurs de navette : feuille de route, GPS, embarquement QR et incidents (US 19 à 26)."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from jose import JWTError, jwt

from .config import settings
from .db import database
from .dependencies import current_user
from .geo import haversine_km
from .models import BoardingCreate, IncidentCreate, PositionCreate, ServiceStart
from .notifications import notify_line_followers, notify_users
from .routes_fleet import active_assignment_filter
from .routes_network_admin import ordered_stops, progress_index
from .serializers import entity_response

router = APIRouter(tags=["Navettes en temps réel"])

QR_CODE_LIFETIME = timedelta(minutes=5)
APPROACH_DISTANCE_KM = 0.5
INCIDENT_LABELS = {"embouteillage": "Embouteillage majeur", "panne": "Panne", "retard": "Retard", "autre": "Incident"}


async def shuttle_profile(user: dict) -> dict:
    if user.get("role") != "shuttle_driver":
        raise HTTPException(status_code=403, detail="Espace réservé aux chauffeurs de navette")
    driver = await database.shuttle_drivers.find_one({"user_id": user["_id"]})
    if not driver:
        raise HTTPException(status_code=404, detail="Aucune fiche chauffeur n'est associée à ce compte")
    return driver


async def active_service(driver: dict) -> dict:
    service = await database.services.find_one({"driver_id": driver["_id"], "status": "active"})
    if not service:
        raise HTTPException(status_code=409, detail="Démarrez votre service avant cette action")
    return service


@router.get("/api/shuttle/assignments")
async def my_assignments(user: dict = Depends(current_user)) -> list[dict]:
    driver = await shuttle_profile(user)
    assignments = await database.assignments.find({"driver_id": driver["_id"], **active_assignment_filter()}).to_list(length=100)
    lines = {item["_id"]: item for item in await database.lines.find({"_id": {"$in": [a["line_id"] for a in assignments]}}).to_list(length=100)}
    vehicles = {item["_id"]: item for item in await database.vehicles.find({"_id": {"$in": [a["vehicle_id"] for a in assignments]}}).to_list(length=100)}
    result = []
    for item in assignments:
        line, vehicle = lines.get(item["line_id"]), vehicles.get(item["vehicle_id"])
        if not line:
            continue
        result.append({
            **entity_response(dict(item)),
            "line": {"id": line["_id"], "name": line["name"], "code": line["code"], "stops_count": len(line.get("stop_ids", []))},
            "vehicle": {"id": vehicle["_id"], "model": vehicle["model"], "registration": vehicle["registration"], "capacity": vehicle["capacity"]} if vehicle else None,
        })
    return result


async def expected_passengers(line_id: str, stop_ids: list[str]) -> dict[str, int]:
    """Estimation du nombre de passagers attendus par arrêt : moyenne des embarquements des 10 derniers services."""
    services = await database.services.find({"line_id": line_id, "status": "ended"}).sort("started_at", -1).to_list(length=10)
    if not services:
        return {stop_id: 0 for stop_id in stop_ids}
    counts = {stop_id: 0 for stop_id in stop_ids}
    async for boarding in database.boardings.find({"service_id": {"$in": [s["_id"] for s in services]}}):
        if boarding.get("stop_id") in counts:
            counts[boarding["stop_id"]] += 1
    return {stop_id: round(count / len(services)) for stop_id, count in counts.items()}


async def roadmap(service: dict) -> dict:
    line = await database.lines.find_one({"_id": service["line_id"]})
    stops = await ordered_stops(line) if line else []
    expected = await expected_passengers(service["line_id"], [stop["id"] for stop in stops])
    boarded: dict[str, int] = {}
    async for boarding in database.boardings.find({"service_id": service["_id"]}):
        boarded[boarding.get("stop_id")] = boarded.get(boarding.get("stop_id"), 0) + 1
    next_index = progress_index(service["last_position"], stops) if service.get("last_position") and stops else 0
    vehicle = await database.vehicles.find_one({"_id": service["vehicle_id"]})
    total_boarded = sum(boarded.values())
    return {
        "service_id": service["_id"],
        "assignment_id": service["assignment_id"],
        "started_at": service["started_at"],
        "line": {"id": line["_id"], "name": line["name"], "code": line["code"]} if line else None,
        "vehicle": {"model": vehicle["model"], "registration": vehicle["registration"], "capacity": vehicle["capacity"]} if vehicle else None,
        "delay_minutes": service.get("delay_minutes", 0),
        "last_position": service.get("last_position"),
        "boarded_total": total_boarded,
        "occupancy_rate": round(total_boarded / vehicle["capacity"] * 100) if vehicle and vehicle["capacity"] else 0,
        "stops": [
            {**stop, "expected_passengers": expected.get(stop["id"], 0), "boarded": boarded.get(stop["id"], 0), "passed": index < next_index, "current": index == next_index}
            for index, stop in enumerate(stops)
        ],
    }


@router.post("/api/shuttle/service/start", status_code=status.HTTP_201_CREATED)
async def start_service(data: ServiceStart, user: dict = Depends(current_user)) -> dict:
    driver = await shuttle_profile(user)
    if await database.services.find_one({"driver_id": driver["_id"], "status": "active"}):
        raise HTTPException(status_code=409, detail="Un service est déjà en cours")
    assignment = await database.assignments.find_one({"_id": data.assignment_id, "driver_id": driver["_id"], **active_assignment_filter()})
    if not assignment:
        raise HTTPException(status_code=404, detail="Cette ligne ne vous est pas affectée")
    if await database.services.find_one({"line_id": assignment["line_id"], "vehicle_id": assignment["vehicle_id"], "status": "active"}):
        raise HTTPException(status_code=409, detail="Ce véhicule est déjà en service sur la ligne")
    service = {
        "_id": str(uuid4()),
        "assignment_id": assignment["_id"],
        "line_id": assignment["line_id"],
        "vehicle_id": assignment["vehicle_id"],
        "driver_id": driver["_id"],
        "status": "active",
        "delay_minutes": 0,
        "last_position": None,
        "approach_notified": [],
        "started_at": datetime.now(timezone.utc),
        "ended_at": None,
    }
    await database.services.insert_one(service)
    line = await database.lines.find_one({"_id": assignment["line_id"]})
    await notify_line_followers(assignment["line_id"], "Navette en service", f"La navette de la ligne {line['code']} a démarré son service.", "service")
    return await roadmap(service)


@router.get("/api/shuttle/service/current")
async def current_service(user: dict = Depends(current_user)) -> dict | None:
    driver = await shuttle_profile(user)
    service = await database.services.find_one({"driver_id": driver["_id"], "status": "active"})
    return await roadmap(service) if service else None


@router.post("/api/shuttle/service/end")
async def end_service(user: dict = Depends(current_user)) -> dict:
    service = await active_service(await shuttle_profile(user))
    ended_at = datetime.now(timezone.utc)
    await database.services.update_one({"_id": service["_id"]}, {"$set": {"status": "ended", "ended_at": ended_at}})
    boarded = await database.boardings.count_documents({"service_id": service["_id"]})
    return {"service_id": service["_id"], "ended_at": ended_at, "boarded_total": boarded}


@router.post("/api/shuttle/positions", status_code=status.HTTP_201_CREATED)
async def share_position(data: PositionCreate, user: dict = Depends(current_user)) -> dict:
    service = await active_service(await shuttle_profile(user))
    now = datetime.now(timezone.utc)
    position = {"latitude": data.latitude, "longitude": data.longitude, "recorded_at": now}
    await database.positions.insert_one({"_id": str(uuid4()), "service_id": service["_id"], "assignment_id": service["assignment_id"], "line_id": service["line_id"], **position})
    await database.services.update_one({"_id": service["_id"]}, {"$set": {"last_position": position}})
    # Notification d'approche : une seule fois par arrêt et par service.
    line = await database.lines.find_one({"_id": service["line_id"]})
    stops = await ordered_stops(line) if line else []
    already = set(service.get("approach_notified", []))
    for stop in stops:
        if stop["id"] in already:
            continue
        if haversine_km(data.latitude, data.longitude, stop["latitude"], stop["longitude"]) <= APPROACH_DISTANCE_KM:
            await database.services.update_one({"_id": service["_id"]}, {"$addToSet": {"approach_notified": stop["id"]}})
            await notify_line_followers(service["line_id"], "Navette en approche", f"La navette de la ligne {line['code']} approche de l'arrêt {stop['name']}.", "approche")
            break
    return {"recorded_at": now}


@router.post("/api/shuttle/incidents", status_code=status.HTTP_201_CREATED)
async def report_incident(data: IncidentCreate, user: dict = Depends(current_user)) -> dict:
    driver = await shuttle_profile(user)
    service = await active_service(driver)
    incident = {
        "_id": str(uuid4()),
        "service_id": service["_id"],
        "assignment_id": service["assignment_id"],
        "line_id": service["line_id"],
        "driver_id": driver["_id"],
        "type": data.type,
        "description": data.description.strip(),
        "delay_minutes": data.delay_minutes,
        "created_at": datetime.now(timezone.utc),
    }
    await database.incidents.insert_one(incident)
    total_delay = service.get("delay_minutes", 0) + data.delay_minutes
    await database.services.update_one({"_id": service["_id"]}, {"$set": {"delay_minutes": total_delay}})
    line = await database.lines.find_one({"_id": service["line_id"]})
    label = INCIDENT_LABELS[data.type]
    notified = await notify_line_followers(
        service["line_id"],
        f"{label} sur la ligne {line['code']}",
        f"{label} : retard estimé de {data.delay_minutes} min (retard cumulé {total_delay} min). {data.description}".strip(),
        "retard",
    )
    return {**entity_response(incident), "total_delay_minutes": total_delay, "notified_passengers": notified}


# --- QR Code et embarquement ---

@router.get("/api/passengers/qr-code")
async def boarding_code(user: dict = Depends(current_user)) -> dict:
    if user.get("blocked"):
        raise HTTPException(status_code=403, detail="Votre compte est bloqué")
    expires_at = datetime.now(timezone.utc) + QR_CODE_LIFETIME
    code = jwt.encode({"sub": user["_id"], "purpose": "boarding", "exp": expires_at}, settings.jwt_secret, algorithm="HS256")
    return {"code": code, "expires_at": expires_at, "passenger_name": f"{user['first_name']} {user['last_name']}"}


@router.post("/api/shuttle/boardings", status_code=status.HTTP_201_CREATED)
async def validate_boarding(data: BoardingCreate, user: dict = Depends(current_user)) -> dict:
    service = await active_service(await shuttle_profile(user))
    try:
        payload = jwt.decode(data.code.strip(), settings.jwt_secret, algorithms=["HS256"])
    except JWTError as exc:
        raise HTTPException(status_code=400, detail="QR Code invalide ou expiré : demandez au passager de l'actualiser") from exc
    if payload.get("purpose") != "boarding":
        raise HTTPException(status_code=400, detail="Ce QR Code n'est pas un titre de transport")
    passenger = await database.users.find_one({"_id": payload.get("sub")})
    if not passenger or passenger.get("blocked"):
        raise HTTPException(status_code=400, detail="Passager inconnu ou bloqué")
    if await database.boardings.find_one({"service_id": service["_id"], "passenger_id": passenger["_id"]}):
        raise HTTPException(status_code=409, detail=f"{passenger['first_name']} {passenger['last_name']} est déjà à bord")
    vehicle = await database.vehicles.find_one({"_id": service["vehicle_id"]})
    on_board = await database.boardings.count_documents({"service_id": service["_id"]})
    if vehicle and on_board >= vehicle["capacity"]:
        raise HTTPException(status_code=409, detail="La navette est complète")
    stop_id = None
    line = await database.lines.find_one({"_id": service["line_id"]})
    stops = await ordered_stops(line) if line else []
    if stops and service.get("last_position"):
        position = service["last_position"]
        stop_id = min(stops, key=lambda s: haversine_km(position["latitude"], position["longitude"], s["latitude"], s["longitude"]))["id"]
    boarding = {
        "_id": str(uuid4()),
        "service_id": service["_id"],
        "assignment_id": service["assignment_id"],
        "line_id": service["line_id"],
        "passenger_id": passenger["_id"],
        "stop_id": stop_id,
        "status": "validated",
        "validated_at": datetime.now(timezone.utc),
    }
    await database.boardings.insert_one(boarding)
    await notify_users([passenger["_id"]], "Embarquement validé", f"Bienvenue à bord de la ligne {line['code'] if line else ''}.", "embarquement", "/boarding-pass")
    return {**entity_response(boarding), "passenger_name": f"{passenger['first_name']} {passenger['last_name']}", "on_board": on_board + 1}


@router.get("/api/passengers/boardings")
async def my_boardings(user: dict = Depends(current_user)) -> list[dict]:
    boardings = await database.boardings.find({"passenger_id": user["_id"]}).sort("validated_at", -1).to_list(length=50)
    lines = {item["_id"]: item for item in await database.lines.find({"_id": {"$in": [b["line_id"] for b in boardings]}}).to_list(length=100)}
    return [{**entity_response(item), "line_name": lines.get(item["line_id"], {}).get("name", "Ligne supprimée")} for item in boardings]

