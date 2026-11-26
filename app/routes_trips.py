from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status

from .db import database
from .dependencies import current_user
from .models import TripRequest, TripRequestCreate, TripRequestReview
from .serializers import entity_response

router = APIRouter(prefix="/api/trips", tags=["Demandes de trajet"])


@router.post("", response_model=TripRequest, status_code=status.HTTP_201_CREATED)
async def create_trip_request(data: TripRequestCreate, user: dict = Depends(current_user)) -> dict:
    application = await database.driver_applications.find_one({"user_id": data.driver_id, "status": "approved"})
    if not application:
        raise HTTPException(status_code=404, detail="Chauffeur indisponible")
    if user.get("role") == "driver":
        raise HTTPException(status_code=400, detail="Un chauffeur ne peut pas proposer son propre trajet")
    preference = await database.driver_preferences.find_one({"_id": data.driver_id})
    automatic = preference and preference.get("acceptance_mode") == "automatic"
    request = {
        "_id": str(uuid4()),
        "driver_id": data.driver_id,
        "passenger_id": user["_id"],
        "origin": data.origin.strip(),
        "destination": data.destination.strip(),
        "scheduled_at": data.scheduled_at,
        "estimated_duration_minutes": data.estimated_duration_minutes,
        "status": "accepted" if automatic else "pending",
        "created_at": datetime.now(timezone.utc),
        "reviewed_at": None,
        "estimated_arrival_at": None,
        "payment_status": "unpaid",
    }
    await database.trip_requests.insert_one(request)
    return entity_response(request)


@router.get("/mine", response_model=list[TripRequest])
async def list_my_trip_requests(user: dict = Depends(current_user)) -> list[dict]:
    query = {"$or": [{"passenger_id": user["_id"]}, {"driver_id": user["_id"]}]}
    requests = await database.trip_requests.find(query).sort("created_at", -1).to_list(length=200)
    return [entity_response(item) for item in requests]


@router.put("/{trip_id}", response_model=TripRequest)
async def review_trip_request(
    trip_id: str,
    data: TripRequestReview,
    user: dict = Depends(current_user),
) -> dict:
    trip_request = await database.trip_requests.find_one({"_id": trip_id})
    if not trip_request:
        raise HTTPException(status_code=404, detail="Demande de trajet introuvable")
    current_status = trip_request["status"]
    is_driver = trip_request["driver_id"] == user["_id"]
    is_passenger = trip_request["passenger_id"] == user["_id"]
    if data.status == "cancelled":
        if not is_passenger or current_status not in {"pending", "accepted"}:
            raise HTTPException(status_code=409, detail="Ce trajet ne peut plus être annulé")
    elif data.status in {"accepted", "rejected"}:
        if not is_driver or current_status != "pending":
            raise HTTPException(status_code=409, detail="Cette demande a déjà été traitée")
        if data.status == "accepted" and data.estimated_arrival_at is None:
            raise HTTPException(status_code=400, detail="L'heure d'arrivée prévue est obligatoire")
    elif data.status == "started":
        if not is_driver or current_status != "accepted":
            raise HTTPException(status_code=409, detail="Le trajet doit être accepté avant de commencer")
    elif data.status == "completed":
        if not is_driver or current_status != "started":
            raise HTTPException(status_code=409, detail="Le trajet doit être commencé avant d'être terminé")
    await database.trip_requests.update_one(
        {"_id": trip_id},
        {"$set": {
            "status": data.status,
            "reviewed_at": datetime.now(timezone.utc),
            "estimated_arrival_at": data.estimated_arrival_at or trip_request.get("estimated_arrival_at"),
        }},
    )
    return entity_response(await database.trip_requests.find_one({"_id": trip_id}))
