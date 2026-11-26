"""Véhicules, chauffeurs de navette et affectations aux lignes (Sprint 1, US 5)."""
from datetime import date, datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pymongo import ReturnDocument

from .db import database
from .dependencies import admin_user
from .models import Assignment, AssignmentCreate, ShuttleDriver, ShuttleDriverCreate, Vehicle, VehicleCreate
from .security import hash_password
from .serializers import entity_response

router = APIRouter(prefix="/api/admin", tags=["Flotte de navettes"])


# --- Véhicules ---

@router.get("/vehicles", response_model=list[Vehicle])
async def list_vehicles(_: dict = Depends(admin_user)) -> list[dict]:
    vehicles = await database.vehicles.find().sort("registration", 1).to_list(length=500)
    return [{"is_available": True, **entity_response(item)} for item in vehicles]


@router.post("/vehicles", response_model=Vehicle, status_code=status.HTTP_201_CREATED)
async def create_vehicle(data: VehicleCreate, _: dict = Depends(admin_user)) -> dict:
    registration = data.registration.strip().upper()
    if await database.vehicles.find_one({"registration": registration}):
        raise HTTPException(status_code=409, detail="Un véhicule avec cette immatriculation existe déjà")
    document = {"_id": str(uuid4()), **data.model_dump(), "registration": registration, "model": data.model.strip()}
    await database.vehicles.insert_one(document)
    return entity_response(document)


@router.put("/vehicles/{vehicle_id}", response_model=Vehicle)
async def update_vehicle(vehicle_id: str, data: VehicleCreate, _: dict = Depends(admin_user)) -> dict:
    registration = data.registration.strip().upper()
    if await database.vehicles.find_one({"registration": registration, "_id": {"$ne": vehicle_id}}):
        raise HTTPException(status_code=409, detail="Un véhicule avec cette immatriculation existe déjà")
    result = await database.vehicles.find_one_and_update(
        {"_id": vehicle_id},
        {"$set": {**data.model_dump(), "registration": registration, "model": data.model.strip()}},
        return_document=ReturnDocument.AFTER,
    )
    if not result:
        raise HTTPException(status_code=404, detail="Véhicule introuvable")
    return entity_response(result)


@router.delete("/vehicles/{vehicle_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_vehicle(vehicle_id: str, _: dict = Depends(admin_user)) -> None:
    if await database.assignments.find_one({"vehicle_id": vehicle_id, **active_assignment_filter()}):
        raise HTTPException(status_code=409, detail="Ce véhicule est affecté à une ligne. Supprimez d'abord l'affectation.")
    result = await database.vehicles.delete_one({"_id": vehicle_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Véhicule introuvable")


# --- Chauffeurs de navette ---

def shuttle_driver_response(driver: dict, user: dict | None) -> dict:
    response = entity_response(dict(driver))
    response.setdefault("is_available", True)
    response["email"] = user["email"] if user else None
    response["user_id"] = user["_id"] if user else None
    return response


async def drivers_with_accounts(drivers: list[dict]) -> list[dict]:
    user_ids = [item.get("user_id") for item in drivers if item.get("user_id")]
    users = await database.users.find({"_id": {"$in": user_ids}}).to_list(length=500)
    users_by_id = {user["_id"]: user for user in users}
    return [shuttle_driver_response(item, users_by_id.get(item.get("user_id"))) for item in drivers]


async def upsert_driver_account(data: ShuttleDriverCreate, existing_user_id: str | None) -> str | None:
    """Crée ou met à jour le compte de connexion (rôle shuttle_driver) associé au chauffeur."""
    if existing_user_id:
        changes = {"first_name": data.first_name.strip(), "last_name": data.last_name.strip(), "phone": data.phone.strip()}
        if data.email:
            email = data.email.lower()
            if await database.users.find_one({"email": email, "_id": {"$ne": existing_user_id}}):
                raise HTTPException(status_code=409, detail="Cet email est déjà utilisé")
            changes["email"] = email
        if data.password:
            changes["password_hash"] = hash_password(data.password)
        await database.users.update_one({"_id": existing_user_id}, {"$set": changes})
        return existing_user_id
    if not data.email:
        return None
    if not data.password:
        raise HTTPException(status_code=400, detail="Un mot de passe est requis pour créer le compte du chauffeur")
    email = data.email.lower()
    if await database.users.find_one({"email": email}):
        raise HTTPException(status_code=409, detail="Cet email est déjà utilisé")
    user_id = str(uuid4())
    await database.users.insert_one({
        "_id": user_id,
        "first_name": data.first_name.strip(),
        "last_name": data.last_name.strip(),
        "email": email,
        "phone": data.phone.strip(),
        "role": "shuttle_driver",
        "driver_status": None,
        "password_hash": hash_password(data.password),
        "created_at": datetime.now(timezone.utc),
    })
    return user_id


def driver_fields(data: ShuttleDriverCreate) -> dict:
    return {
        "first_name": data.first_name.strip(),
        "last_name": data.last_name.strip(),
        "phone": data.phone.strip(),
        "license_number": data.license_number.strip(),
        "is_available": data.is_available,
    }


@router.get("/shuttle-drivers", response_model=list[ShuttleDriver])
async def list_shuttle_drivers(_: dict = Depends(admin_user)) -> list[dict]:
    drivers = await database.shuttle_drivers.find().sort("last_name", 1).to_list(length=500)
    return await drivers_with_accounts(drivers)


@router.post("/shuttle-drivers", response_model=ShuttleDriver, status_code=status.HTTP_201_CREATED)
async def create_shuttle_driver(data: ShuttleDriverCreate, _: dict = Depends(admin_user)) -> dict:
    user_id = await upsert_driver_account(data, None)
    document = {"_id": str(uuid4()), **driver_fields(data), "user_id": user_id}
    await database.shuttle_drivers.insert_one(document)
    return (await drivers_with_accounts([document]))[0]


@router.put("/shuttle-drivers/{driver_id}", response_model=ShuttleDriver)
async def update_shuttle_driver(driver_id: str, data: ShuttleDriverCreate, _: dict = Depends(admin_user)) -> dict:
    driver = await database.shuttle_drivers.find_one({"_id": driver_id})
    if not driver:
        raise HTTPException(status_code=404, detail="Chauffeur introuvable")
    user_id = await upsert_driver_account(data, driver.get("user_id"))
    updated = await database.shuttle_drivers.find_one_and_update(
        {"_id": driver_id},
        {"$set": {**driver_fields(data), "user_id": user_id}},
        return_document=ReturnDocument.AFTER,
    )
    return (await drivers_with_accounts([updated]))[0]


@router.delete("/shuttle-drivers/{driver_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_shuttle_driver(driver_id: str, _: dict = Depends(admin_user)) -> None:
    driver = await database.shuttle_drivers.find_one({"_id": driver_id})
    if not driver:
        raise HTTPException(status_code=404, detail="Chauffeur introuvable")
    if await database.assignments.find_one({"driver_id": driver_id, **active_assignment_filter()}):
        raise HTTPException(status_code=409, detail="Ce chauffeur est affecté à une ligne. Supprimez d'abord l'affectation.")
    await database.shuttle_drivers.delete_one({"_id": driver_id})
    if driver.get("user_id"):
        await database.users.delete_one({"_id": driver["user_id"], "role": "shuttle_driver"})


# --- Affectations ---

def active_assignment_filter() -> dict:
    today = date.today().isoformat()
    return {"$or": [{"end_date": None}, {"end_date": {"$exists": False}}, {"end_date": {"$gte": today}}]}


def periods_overlap(start_a: str | None, end_a: str | None, start_b: str | None, end_b: str | None) -> bool:
    start_a, start_b = start_a or "0000-01-01", start_b or "0000-01-01"
    end_a, end_b = end_a or "9999-12-31", end_b or "9999-12-31"
    return start_a <= end_b and start_b <= end_a


async def check_availability(data: AssignmentCreate, assignment_id: str | None = None) -> None:
    if not await database.lines.find_one({"_id": data.line_id}):
        raise HTTPException(status_code=404, detail="Ligne introuvable")
    vehicle = await database.vehicles.find_one({"_id": data.vehicle_id})
    if not vehicle:
        raise HTTPException(status_code=404, detail="Véhicule introuvable")
    driver = await database.shuttle_drivers.find_one({"_id": data.driver_id})
    if not driver:
        raise HTTPException(status_code=404, detail="Chauffeur introuvable")
    if not vehicle.get("is_available", True):
        raise HTTPException(status_code=409, detail="Ce véhicule est marqué indisponible")
    if not driver.get("is_available", True):
        raise HTTPException(status_code=409, detail="Ce chauffeur est marqué indisponible")
    if data.start_date and data.end_date and data.end_date < data.start_date:
        raise HTTPException(status_code=400, detail="La date de fin doit suivre la date de début")
    start = data.start_date.isoformat() if data.start_date else None
    end = data.end_date.isoformat() if data.end_date else None
    others = await database.assignments.find({
        "_id": {"$ne": assignment_id},
        "$or": [{"vehicle_id": data.vehicle_id}, {"driver_id": data.driver_id}],
    }).to_list(length=500)
    for other in others:
        if periods_overlap(start, end, other.get("start_date"), other.get("end_date")):
            resource = "Le véhicule" if other["vehicle_id"] == data.vehicle_id else "Le chauffeur"
            raise HTTPException(status_code=409, detail=f"{resource} est déjà affecté sur cette période")


def assignment_document(data: AssignmentCreate) -> dict:
    return {
        "line_id": data.line_id,
        "vehicle_id": data.vehicle_id,
        "driver_id": data.driver_id,
        "start_date": data.start_date.isoformat() if data.start_date else None,
        "end_date": data.end_date.isoformat() if data.end_date else None,
    }


@router.get("/assignments", response_model=list[Assignment])
async def list_assignments(_: dict = Depends(admin_user)) -> list[dict]:
    return [entity_response(item) for item in await database.assignments.find().to_list(length=500)]


@router.post("/assignments", response_model=Assignment, status_code=status.HTTP_201_CREATED)
async def create_assignment(data: AssignmentCreate, _: dict = Depends(admin_user)) -> dict:
    await check_availability(data)
    document = {"_id": str(uuid4()), **assignment_document(data)}
    await database.assignments.insert_one(document)
    return entity_response(document)


@router.put("/assignments/{assignment_id}", response_model=Assignment)
async def update_assignment(assignment_id: str, data: AssignmentCreate, _: dict = Depends(admin_user)) -> dict:
    await check_availability(data, assignment_id)
    result = await database.assignments.find_one_and_update(
        {"_id": assignment_id}, {"$set": assignment_document(data)}, return_document=ReturnDocument.AFTER
    )
    if not result:
        raise HTTPException(status_code=404, detail="Affectation introuvable")
    return entity_response(result)


@router.delete("/assignments/{assignment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_assignment(assignment_id: str, _: dict = Depends(admin_user)) -> None:
    if await database.services.find_one({"assignment_id": assignment_id, "status": "active"}):
        raise HTTPException(status_code=409, detail="Le service de cette affectation est en cours")
    result = await database.assignments.delete_one({"_id": assignment_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Affectation introuvable")
