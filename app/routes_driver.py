from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status

from .db import database
from .dependencies import current_user
from .models import DriverApplication, DriverPreference, DriverPublicProfile
from .serializers import entity_response

router = APIRouter(prefix="/api/drivers", tags=["Chauffeurs"])
UPLOAD_ROOT = Path(__file__).resolve().parents[1] / "uploads" / "driver-documents"
ALLOWED_TYPES = {"application/pdf", "image/jpeg", "image/png"}
MAX_FILE_SIZE = 8 * 1024 * 1024
DOCUMENT_FIELDS = {
    "identity_document": "Pièce d'identité",
    "driving_license": "Permis de conduire",
    "vehicle_registration": "Carte grise",
    "insurance": "Assurance",
    "vehicle_inspection": "Contrôle technique",
}


@router.get("/preferences", response_model=DriverPreference)
async def get_driver_preferences(user: dict = Depends(current_user)) -> dict:
    if user.get("role") != "driver":
        raise HTTPException(status_code=403, detail="Cette option est réservée aux conducteurs")
    preference = await database.driver_preferences.find_one({"_id": user["_id"]})
    return {"acceptance_mode": preference.get("acceptance_mode", "manual") if preference else "manual"}


@router.put("/preferences", response_model=DriverPreference)
async def update_driver_preferences(data: DriverPreference, user: dict = Depends(current_user)) -> dict:
    if user.get("role") != "driver":
        raise HTTPException(status_code=403, detail="Cette option est réservée aux conducteurs")
    await database.driver_preferences.update_one(
        {"_id": user["_id"]},
        {"$set": {"acceptance_mode": data.acceptance_mode}},
        upsert=True,
    )
    return data.model_dump()


async def save_document(user_id: str, document_type: str, upload: UploadFile) -> dict:
    if upload.content_type not in ALLOWED_TYPES:
        raise HTTPException(status_code=400, detail=f"Format non accepté pour {DOCUMENT_FIELDS[document_type]}")
    content = await upload.read(MAX_FILE_SIZE + 1)
    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="Chaque document doit faire 8 Mo maximum")
    extension = Path(upload.filename or "").suffix.lower()
    document_id = str(uuid4())
    target_dir = UPLOAD_ROOT / user_id
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{document_id}{extension}"
    target.write_bytes(content)
    return {"id": document_id, "type": document_type, "filename": upload.filename, "path": str(target)}


@router.post("/application", response_model=DriverApplication, status_code=status.HTTP_201_CREATED)
async def submit_application(
    first_name: str = Form(...),
    last_name: str = Form(...),
    phone: str = Form(...),
    vehicle_registration: str = Form(...),
    vehicle_model: str = Form(...),
    vehicle_capacity: int = Form(...),
    identity_document: UploadFile = File(...),
    driving_license: UploadFile = File(...),
    vehicle_registration_document: UploadFile = File(...),
    insurance: UploadFile = File(...),
    vehicle_inspection: UploadFile = File(...),
    user: dict = Depends(current_user),
) -> dict:
    if user.get("role") != "driver":
        raise HTTPException(status_code=403, detail="Cette démarche est réservée aux chauffeurs")
    existing = await database.driver_applications.find_one({"user_id": user["_id"], "status": {"$in": ["pending", "approved"]}})
    if existing:
        raise HTTPException(status_code=409, detail="Une demande existe déjà pour ce compte")
    if vehicle_capacity < 1 or vehicle_capacity > 200:
        raise HTTPException(status_code=400, detail="La capacité du véhicule doit être comprise entre 1 et 200")
    uploads = {
        "identity_document": identity_document,
        "driving_license": driving_license,
        "vehicle_registration": vehicle_registration_document,
        "insurance": insurance,
        "vehicle_inspection": vehicle_inspection,
    }
    documents = [await save_document(user["_id"], key, upload) for key, upload in uploads.items()]
    application = {
        "_id": str(uuid4()),
        "user_id": user["_id"],
        "status": "pending",
        "submitted_at": datetime.now(timezone.utc),
        "reviewed_at": None,
        "rejection_reason": None,
        "documents": documents,
        "vehicle": {"registration": vehicle_registration.strip(), "model": vehicle_model.strip(), "capacity": vehicle_capacity},
    }
    await database.driver_applications.insert_one(application)
    await database.users.update_one({"_id": user["_id"]}, {"$set": {"driver_status": "pending"}})
    response = entity_response(application)
    response["driver_name"] = f"{user.get('first_name', '')} {user.get('last_name', '')}".strip() or "Chauffeur"
    response["driver_email"] = user.get("email", "inconnu@example.com")
    response["driver_phone"] = user.get("phone", phone)
    response["documents"] = [{"id": item["id"], "type": item["type"], "filename": item["filename"]} for item in response["documents"]]
    return response


@router.get("/application", response_model=DriverApplication)
async def get_application(user: dict = Depends(current_user)) -> dict:
    application = await database.driver_applications.find_one({"user_id": user["_id"]}, sort=[("submitted_at", -1)])
    if not application:
        raise HTTPException(status_code=404, detail="Aucune demande chauffeur trouvée")
    response = entity_response(application)
    response["driver_name"] = f"{user.get('first_name', '')} {user.get('last_name', '')}".strip() or "Chauffeur"
    response["driver_email"] = user.get("email", "inconnu@example.com")
    response["driver_phone"] = user.get("phone", "Non renseigné")
    response["documents"] = [{"id": item["id"], "type": item["type"], "filename": item["filename"]} for item in response["documents"]]
    return response


@router.get("/available", response_model=list[DriverPublicProfile])
async def list_available_drivers(
    search: str | None = Query(default=None, max_length=100),
    min_capacity: int | None = Query(default=None, ge=1, le=200),
    _: dict = Depends(current_user),
) -> list[dict]:
    applications = await database.driver_applications.find({"status": "approved"}).to_list(length=500)
    users = await database.users.find({"_id": {"$in": [item["user_id"] for item in applications]}}).to_list(length=500)
    users_by_id = {user["_id"]: user for user in users}
    results = [
        {"id": item["user_id"], "first_name": users_by_id[item["user_id"]]["first_name"], "last_name": users_by_id[item["user_id"]]["last_name"], "phone": users_by_id[item["user_id"]]["phone"], "vehicle": item["vehicle"]}
        for item in applications if item["user_id"] in users_by_id
    ]
    normalized_search = search.strip().lower() if search else None
    return [
        driver for driver in results
        if (not normalized_search or normalized_search in f"{driver['first_name']} {driver['last_name']} {driver['vehicle']['model']} {driver['vehicle']['registration']}".lower())
        and (min_capacity is None or driver["vehicle"].get("capacity", 0) >= min_capacity)
    ]
