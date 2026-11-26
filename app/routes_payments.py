from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status

from .db import database
from .dependencies import current_user
from .models import PaymentCreate, PaymentResponse

router = APIRouter(prefix="/api/payments", tags=["Paiements"])


@router.post("/{trip_id}", response_model=PaymentResponse, status_code=status.HTTP_201_CREATED)
async def pay_for_trip(trip_id: str, data: PaymentCreate, user: dict = Depends(current_user)) -> dict:
    trip = await database.trip_requests.find_one({"_id": trip_id, "passenger_id": user["_id"]})
    if not trip:
        raise HTTPException(status_code=404, detail="Trajet introuvable")
    if trip.get("status") != "accepted":
        raise HTTPException(status_code=409, detail="Le paiement est disponible après acceptation du trajet")
    if trip.get("payment_status") == "paid":
        raise HTTPException(status_code=409, detail="Ce trajet est déjà payé")
    payment = {
        "_id": str(uuid4()),
        "trip_id": trip_id,
        "status": "paid",
        "method": data.method,
        "amount": round(max(trip.get("estimated_duration_minutes", 30) * 0.5, 1), 2),
        "created_at": datetime.now(timezone.utc),
    }
    await database.payments.insert_one(payment)
    await database.trip_requests.update_one({"_id": trip_id}, {"$set": {"payment_status": "paid"}})
    return {**payment, "id": payment.pop("_id")}
