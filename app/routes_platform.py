from datetime import datetime, timezone
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException

from .db import database
from .dependencies import admin_user, current_user
from .models import ReportCreate, ReviewCreate

router = APIRouter(tags=["Fonctionnalités plateforme"])


@router.get("/api/drivers/earnings")
async def driver_earnings(user: dict = Depends(current_user)) -> dict:
    if user.get("role") != "driver":
        raise HTTPException(status_code=403, detail="Accès réservé aux conducteurs")
    trips = await database.trip_requests.find({"driver_id": user["_id"], "payment_status": "paid"}).to_list(length=1000)
    trip_amount = round(sum(max(item.get("estimated_duration_minutes", 30) * 0.5, 1) for item in trips), 2)
    # Gains issus des trajets publiés : cumul des réservations payées, détaillé par trajet.
    rides = {item["_id"]: item for item in await database.rides.find({"driver_id": user["_id"]}).to_list(length=1000)}
    by_ride: dict[str, dict] = {}
    async for reservation in database.reservations.find({"ride_id": {"$in": list(rides)}, "status": "paid"}):
        ride = rides[reservation["ride_id"]]
        item = by_ride.setdefault(ride["_id"], {"ride_id": ride["_id"], "origin": ride["origin"], "destination": ride["destination"], "departure_at": ride["departure_at"], "seats": 0, "amount": 0.0})
        item["seats"] += reservation["seats"]
        item["amount"] = round(item["amount"] + reservation["amount"], 2)
    rides_amount = round(sum(item["amount"] for item in by_ride.values()), 2)
    return {
        "total": round(trip_amount + rides_amount, 2),
        "paid_trips": len(trips),
        "trip_requests_total": trip_amount,
        "rides_total": rides_amount,
        "paid_rides": len(by_ride),
        "by_ride": sorted(by_ride.values(), key=lambda item: item["departure_at"], reverse=True),
    }


@router.get("/api/drivers/reviews")
async def driver_reviews(user: dict = Depends(current_user)) -> dict:
    if user.get("role") != "driver":
        raise HTTPException(status_code=403, detail="Accès réservé aux conducteurs")
    reviews = await database.reviews.find({"driver_id": user["_id"]}).sort("created_at", -1).to_list(length=500)
    average = round(sum(item["rating"] for item in reviews) / len(reviews), 1) if reviews else 0
    return {
        "average_rating": average,
        "total_reviews": len(reviews),
        "reviews": [{**item, "id": item.pop("_id")} for item in reviews],
    }


@router.get("/api/trips/{trip_id}/navigation")
async def trip_navigation(trip_id: str, user: dict = Depends(current_user)) -> dict:
    trip = await database.trip_requests.find_one({"_id": trip_id, "$or": [{"driver_id": user["_id"]}, {"passenger_id": user["_id"]}]})
    if not trip:
        raise HTTPException(status_code=404, detail="Trajet introuvable")
    origin = quote(trip["origin"])
    destination = quote(trip["destination"])
    map_url = f"https://www.google.com/maps/dir/?api=1&origin={origin}&destination={destination}"
    return {"origin": trip["origin"], "destination": trip["destination"], "map_url": map_url}


@router.post("/api/trips/{trip_id}/reviews")
async def create_review(trip_id: str, data: ReviewCreate, user: dict = Depends(current_user)) -> dict:
    trip = await database.trip_requests.find_one({"_id": trip_id, "passenger_id": user["_id"], "status": "completed"})
    if not trip:
        raise HTTPException(status_code=404, detail="Vous pouvez noter uniquement un trajet terminé")
    existing = await database.reviews.find_one({"trip_id": trip_id})
    if existing:
        raise HTTPException(status_code=409, detail="Ce trajet est déjà noté")
    review = {"_id": str(uuid4()), "trip_id": trip_id, "driver_id": trip["driver_id"], "passenger_id": user["_id"], **data.model_dump(), "created_at": datetime.now(timezone.utc)}
    await database.reviews.insert_one(review)
    return {**review, "id": review.pop("_id")}


@router.post("/api/reports")
async def create_report(data: ReportCreate, user: dict = Depends(current_user)) -> dict:
    report = {"_id": str(uuid4()), "reporter_id": user["_id"], **data.model_dump(), "status": "open", "created_at": datetime.now(timezone.utc)}
    await database.reports.insert_one(report)
    return {**report, "id": report.pop("_id")}


@router.get("/api/admin/reports")
async def list_reports(_: dict = Depends(admin_user)) -> list[dict]:
    reports = await database.reports.find().sort("created_at", -1).to_list(length=500)
    return [{**item, "id": item.pop("_id")} for item in reports]


@router.put("/api/admin/users/{user_id}/block")
async def block_user(user_id: str, _: dict = Depends(admin_user)) -> dict:
    result = await database.users.update_one({"_id": user_id, "role": {"$ne": "admin"}}, {"$set": {"blocked": True}})
    if not result.matched_count:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable ou non bloquable")
    return {"status": "blocked", "user_id": user_id}
