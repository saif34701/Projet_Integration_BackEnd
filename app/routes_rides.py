"""Trajets de covoiturage publiés par les conducteurs et réservations des passagers (US 9 à 17)."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status

from .db import database
from .dependencies import current_user
from .models import (
    PaymentCreate,
    PaymentResponse,
    Reservation,
    ReservationCreate,
    ReservationUpdate,
    ReviewCreate,
    Ride,
    RideCreate,
    RideStatusUpdate,
)
from .notifications import notify_users

router = APIRouter(tags=["Covoiturage"])

HOLDING_STATUSES = ["confirmed", "paid"]
OPEN_STATUSES = ["pending", "confirmed", "paid"]


def now_local() -> datetime:
    # Les dates de départ sont saisies en heure locale (formulaires web et mobile) et stockées telles quelles.
    return datetime.now()


def naive(value: datetime) -> datetime:
    return value.astimezone().replace(tzinfo=None) if value.tzinfo else value


def full_name(user: dict | None) -> str:
    return f"{user.get('first_name', '')} {user.get('last_name', '')}".strip() if user else "Utilisateur inconnu"


async def require_approved_driver(user: dict) -> None:
    if user.get("role") != "driver":
        raise HTTPException(status_code=403, detail="Seuls les conducteurs peuvent publier des trajets")
    approved = await database.driver_applications.find_one({"user_id": user["_id"], "status": "approved"})
    if not approved and user.get("driver_status") != "approved":
        raise HTTPException(status_code=403, detail="Vos documents doivent être validés par l'administrateur avant de publier un trajet")


async def seats_summary(ride_ids: list[str]) -> dict[str, dict]:
    reservations = await database.reservations.find({"ride_id": {"$in": ride_ids}, "status": {"$in": OPEN_STATUSES}}).to_list(length=5000)
    summary = {ride_id: {"reserved": 0, "pending": 0} for ride_id in ride_ids}
    for item in reservations:
        key = "reserved" if item["status"] in HOLDING_STATUSES else "pending"
        summary[item["ride_id"]][key] += item["seats"]
    return summary


async def driver_ratings(driver_ids: list[str]) -> dict[str, float]:
    pipeline = [{"$match": {"driver_id": {"$in": driver_ids}}}, {"$group": {"_id": "$driver_id", "avg": {"$avg": "$rating"}}}]
    return {item["_id"]: round(item["avg"], 1) async for item in database.reviews.aggregate(pipeline)}


async def rides_response(rides: list[dict]) -> list[dict]:
    if not rides:
        return []
    ride_ids = [ride["_id"] for ride in rides]
    driver_ids = list({ride["driver_id"] for ride in rides})
    seats = await seats_summary(ride_ids)
    ratings = await driver_ratings(driver_ids)
    drivers = {user["_id"]: user for user in await database.users.find({"_id": {"$in": driver_ids}}).to_list(length=500)}
    applications = await database.driver_applications.find({"user_id": {"$in": driver_ids}}).to_list(length=500)
    vehicles = {item["user_id"]: item.get("vehicle") for item in applications if item.get("vehicle")}
    result = []
    for ride in rides:
        summary = seats[ride["_id"]]
        result.append({
            **{key: value for key, value in ride.items() if key != "_id"},
            "id": ride["_id"],
            "driver_name": full_name(drivers.get(ride["driver_id"])),
            "driver_rating": ratings.get(ride["driver_id"], 0),
            "vehicle": vehicles.get(ride["driver_id"]),
            "seats_reserved": summary["reserved"],
            "seats_available": max(ride["seats_total"] - summary["reserved"], 0),
            "pending_requests": summary["pending"],
        })
    return result


async def get_ride_or_404(ride_id: str) -> dict:
    ride = await database.rides.find_one({"_id": ride_id})
    if not ride:
        raise HTTPException(status_code=404, detail="Trajet introuvable")
    return ride


def validate_ride_data(data: RideCreate) -> None:
    if data.origin.lower() == data.destination.lower():
        raise HTTPException(status_code=400, detail="Le point d'arrivée doit être différent du point de départ")
    if naive(data.departure_at) <= now_local() + timedelta(minutes=15):
        raise HTTPException(status_code=400, detail="Le départ doit être prévu au moins 15 minutes à l'avance")
    if data.ride_type == "regulier" and not data.recurrence_days:
        raise HTTPException(status_code=400, detail="Indiquez les jours de circulation d'un trajet régulier")


def ride_fields(data: RideCreate, default_mode: str) -> dict:
    return {
        "origin": data.origin,
        "destination": data.destination,
        "departure_at": naive(data.departure_at),
        "seats_total": data.seats_total,
        "price": round(data.price, 2),
        "ride_type": data.ride_type,
        "recurrence_days": data.recurrence_days if data.ride_type == "regulier" else [],
        "acceptance_mode": data.acceptance_mode or default_mode,
    }


# --- Trajets (conducteur) ---

@router.post("/api/rides", response_model=Ride, status_code=status.HTTP_201_CREATED)
async def publish_ride(data: RideCreate, user: dict = Depends(current_user)) -> dict:
    await require_approved_driver(user)
    validate_ride_data(data)
    preference = await database.driver_preferences.find_one({"_id": user["_id"]})
    default_mode = preference.get("acceptance_mode", "manual") if preference else "manual"
    ride = {
        "_id": str(uuid4()),
        "driver_id": user["_id"],
        **ride_fields(data, default_mode),
        "status": "scheduled",
        "created_at": datetime.now(timezone.utc),
    }
    await database.rides.insert_one(ride)
    return (await rides_response([ride]))[0]


@router.get("/api/rides/search", response_model=list[Ride])
async def search_rides(
    origin: str | None = Query(default=None, max_length=200),
    destination: str | None = Query(default=None, max_length=200),
    date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    seats: int = Query(default=1, ge=1, le=8),
    max_price: float | None = Query(default=None, gt=0),
    sort: str = Query(default="departure", pattern="^(departure|price|rating)$"),
    user: dict = Depends(current_user),
) -> list[dict]:
    query: dict = {"status": "scheduled", "departure_at": {"$gt": now_local()}}
    if date:
        day = datetime.strptime(date, "%Y-%m-%d")
        query["departure_at"] = {"$gt": max(now_local(), day), "$lt": day + timedelta(days=1)}
    rides = await database.rides.find(query).to_list(length=1000)
    origin_text = origin.strip().lower() if origin else ""
    destination_text = destination.strip().lower() if destination else ""
    rides = [
        ride for ride in rides
        if origin_text in ride["origin"].lower() and destination_text in ride["destination"].lower()
        and (max_price is None or ride["price"] <= max_price)
    ]
    results = [ride for ride in await rides_response(rides) if ride["seats_available"] >= seats]
    sorters = {
        "departure": lambda item: item["departure_at"],
        "price": lambda item: (item["price"], item["departure_at"]),
        "rating": lambda item: (-item["driver_rating"], item["departure_at"]),
    }
    return sorted(results, key=sorters[sort])


@router.get("/api/rides/mine", response_model=list[Ride])
async def my_rides(user: dict = Depends(current_user)) -> list[dict]:
    rides = await database.rides.find({"driver_id": user["_id"]}).sort("departure_at", -1).to_list(length=500)
    return await rides_response(rides)


@router.get("/api/rides/{ride_id}", response_model=Ride)
async def get_ride(ride_id: str, _: dict = Depends(current_user)) -> dict:
    return (await rides_response([await get_ride_or_404(ride_id)]))[0]


async def owned_ride(ride_id: str, user: dict) -> dict:
    ride = await get_ride_or_404(ride_id)
    if ride["driver_id"] != user["_id"]:
        raise HTTPException(status_code=403, detail="Ce trajet ne vous appartient pas")
    return ride


@router.put("/api/rides/{ride_id}", response_model=Ride)
async def update_ride(ride_id: str, data: RideCreate, user: dict = Depends(current_user)) -> dict:
    ride = await owned_ride(ride_id, user)
    if ride["status"] != "scheduled":
        raise HTTPException(status_code=409, detail="Seul un trajet planifié peut être modifié")
    validate_ride_data(data)
    reserved = (await seats_summary([ride_id]))[ride_id]["reserved"]
    if data.seats_total < reserved:
        raise HTTPException(status_code=409, detail=f"{reserved} place(s) sont déjà réservées : impossible d'en proposer moins")
    has_passengers = reserved > 0
    if has_passengers and (data.price != ride["price"] or data.origin != ride["origin"] or data.destination != ride["destination"]):
        raise HTTPException(status_code=409, detail="Le prix et l'itinéraire ne peuvent plus changer après une réservation confirmée")
    await database.rides.update_one({"_id": ride_id}, {"$set": ride_fields(data, ride["acceptance_mode"])})
    if has_passengers and naive(data.departure_at) != ride["departure_at"]:
        passengers = await database.reservations.find({"ride_id": ride_id, "status": {"$in": OPEN_STATUSES}}).to_list(length=100)
        await notify_users(
            [item["passenger_id"] for item in passengers],
            "Horaire modifié",
            f"Le départ {ride['origin']} → {ride['destination']} est désormais prévu le {naive(data.departure_at):%d/%m à %H:%M}.",
            "retard",
            "/my-trips",
        )
    return (await rides_response([await get_ride_or_404(ride_id)]))[0]


@router.delete("/api/rides/{ride_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_ride(ride_id: str, user: dict = Depends(current_user)) -> None:
    ride = await owned_ride(ride_id, user)
    if ride["status"] in {"arrived", "completed"}:
        raise HTTPException(status_code=409, detail="Un trajet commencé ou terminé ne peut pas être supprimé")
    reservations = await database.reservations.find({"ride_id": ride_id}).to_list(length=500)
    if not reservations:
        await database.rides.delete_one({"_id": ride_id})
        return
    # Des passagers sont liés au trajet : on l'annule pour garder l'historique.
    await database.rides.update_one({"_id": ride_id}, {"$set": {"status": "cancelled"}})
    open_ids = [item["_id"] for item in reservations if item["status"] in OPEN_STATUSES]
    await database.reservations.update_many({"_id": {"$in": open_ids}}, {"$set": {"status": "cancelled", "cancelled_by": "driver"}})
    await notify_users(
        [item["passenger_id"] for item in reservations if item["_id"] in open_ids],
        "Trajet annulé",
        f"Le conducteur a annulé le trajet {ride['origin']} → {ride['destination']} du {ride['departure_at']:%d/%m à %H:%M}.",
        "annulation",
        "/my-trips",
    )


@router.put("/api/rides/{ride_id}/status", response_model=Ride)
async def update_ride_status(ride_id: str, data: RideStatusUpdate, user: dict = Depends(current_user)) -> dict:
    ride = await owned_ride(ride_id, user)
    passengers = await database.reservations.find({"ride_id": ride_id, "status": {"$in": HOLDING_STATUSES}}).to_list(length=100)
    if data.status == "arrived":
        if ride["status"] != "scheduled":
            raise HTTPException(status_code=409, detail="Le trajet doit être planifié pour signaler votre arrivée")
        if not passengers:
            raise HTTPException(status_code=409, detail="Aucune réservation confirmée sur ce trajet")
        message = f"Votre conducteur est arrivé au point de rendez-vous ({ride['origin']})."
    else:
        if ride["status"] != "arrived":
            raise HTTPException(status_code=409, detail="Signalez d'abord votre arrivée au point de rendez-vous")
        message = f"Le trajet {ride['origin']} → {ride['destination']} est terminé. Vous pouvez noter votre conducteur."
    await database.rides.update_one(
        {"_id": ride_id}, {"$set": {"status": data.status, f"{data.status}_at": datetime.now(timezone.utc)}}
    )
    await notify_users([item["passenger_id"] for item in passengers], "Suivi du trajet", message, "approche", "/my-trips")
    return (await rides_response([await get_ride_or_404(ride_id)]))[0]


# --- Réservations ---

async def reservations_response(reservations: list[dict]) -> list[dict]:
    if not reservations:
        return []
    rides = {ride["id"]: ride for ride in await rides_response(
        await database.rides.find({"_id": {"$in": list({item["ride_id"] for item in reservations})}}).to_list(length=1000)
    )}
    passengers = {user["_id"]: user for user in await database.users.find(
        {"_id": {"$in": list({item["passenger_id"] for item in reservations})}}
    ).to_list(length=1000)}
    reviewed = {item["reservation_id"] async for item in database.reviews.find(
        {"reservation_id": {"$in": [item["_id"] for item in reservations]}}, {"reservation_id": 1}
    )}
    return [{
        **{key: value for key, value in item.items() if key != "_id"},
        "id": item["_id"],
        "passenger_name": full_name(passengers.get(item["passenger_id"])),
        "passenger_phone": passengers.get(item["passenger_id"], {}).get("phone", ""),
        "reviewed": item["_id"] in reviewed,
        "ride": rides.get(item["ride_id"]),
    } for item in reservations]


async def ensure_seats(ride: dict, seats: int, ignore_reservation: str | None = None) -> None:
    query = {"ride_id": ride["_id"], "status": {"$in": HOLDING_STATUSES}, "_id": {"$ne": ignore_reservation}}
    reserved = sum(item["seats"] for item in await database.reservations.find(query).to_list(length=500))
    available = ride["seats_total"] - reserved
    if seats > available:
        raise HTTPException(status_code=409, detail=f"Places insuffisantes : {max(available, 0)} place(s) disponible(s)")


@router.post("/api/reservations", response_model=Reservation, status_code=status.HTTP_201_CREATED)
async def create_reservation(data: ReservationCreate, user: dict = Depends(current_user)) -> dict:
    if user.get("blocked"):
        raise HTTPException(status_code=403, detail="Votre compte est bloqué")
    ride = await get_ride_or_404(data.ride_id)
    if ride["driver_id"] == user["_id"]:
        raise HTTPException(status_code=400, detail="Vous ne pouvez pas réserver votre propre trajet")
    if ride["status"] != "scheduled" or ride["departure_at"] <= now_local():
        raise HTTPException(status_code=409, detail="Ce trajet n'est plus ouvert à la réservation")
    if await database.reservations.find_one({"ride_id": ride["_id"], "passenger_id": user["_id"], "status": {"$in": OPEN_STATUSES}}):
        raise HTTPException(status_code=409, detail="Vous avez déjà une réservation sur ce trajet")
    await ensure_seats(ride, data.seats)
    automatic = ride.get("acceptance_mode") == "automatic"
    reservation = {
        "_id": str(uuid4()),
        "ride_id": ride["_id"],
        "passenger_id": user["_id"],
        "seats": data.seats,
        "amount": round(data.seats * ride["price"], 2),
        "status": "confirmed" if automatic else "pending",
        "payment_status": "unpaid",
        "created_at": datetime.now(timezone.utc),
    }
    await database.reservations.insert_one(reservation)
    await notify_users(
        [ride["driver_id"]],
        "Nouvelle réservation" if automatic else "Nouvelle demande de réservation",
        f"{full_name(user)} {'a réservé' if automatic else 'demande'} {data.seats} place(s) sur {ride['origin']} → {ride['destination']}.",
        "reservation",
        "/my-rides",
    )
    return (await reservations_response([reservation]))[0]


@router.get("/api/reservations/mine", response_model=list[Reservation])
async def my_reservations(user: dict = Depends(current_user)) -> list[dict]:
    reservations = await database.reservations.find({"passenger_id": user["_id"]}).sort("created_at", -1).to_list(length=500)
    return await reservations_response(reservations)


@router.get("/api/rides/{ride_id}/reservations", response_model=list[Reservation])
async def ride_reservations(ride_id: str, user: dict = Depends(current_user)) -> list[dict]:
    await owned_ride(ride_id, user)
    reservations = await database.reservations.find({"ride_id": ride_id}).sort("created_at", 1).to_list(length=500)
    return await reservations_response(reservations)


@router.put("/api/reservations/{reservation_id}", response_model=Reservation)
async def update_reservation(reservation_id: str, data: ReservationUpdate, user: dict = Depends(current_user)) -> dict:
    reservation = await database.reservations.find_one({"_id": reservation_id})
    if not reservation:
        raise HTTPException(status_code=404, detail="Réservation introuvable")
    ride = await get_ride_or_404(reservation["ride_id"])
    is_passenger = reservation["passenger_id"] == user["_id"]
    is_driver = ride["driver_id"] == user["_id"]
    changes: dict = {}
    if data.status in {"confirmed", "rejected"}:
        if not is_driver:
            raise HTTPException(status_code=403, detail="Seul le conducteur peut traiter cette demande")
        if reservation["status"] != "pending":
            raise HTTPException(status_code=409, detail="Cette demande a déjà été traitée")
        if data.status == "confirmed":
            await ensure_seats(ride, reservation["seats"])
        changes["status"] = data.status
        accepted = data.status == "confirmed"
        await notify_users(
            [reservation["passenger_id"]],
            "Réservation acceptée" if accepted else "Réservation refusée",
            f"Votre demande pour {ride['origin']} → {ride['destination']} a été {'acceptée' if accepted else 'refusée'}.",
            "reservation" if accepted else "annulation",
            "/my-trips",
        )
    elif data.status == "cancelled" or data.seats is not None:
        if not is_passenger:
            raise HTTPException(status_code=403, detail="Cette réservation ne vous appartient pas")
        if reservation["status"] not in {"pending", "confirmed"} or ride["status"] != "scheduled":
            raise HTTPException(status_code=409, detail="Cette réservation ne peut plus être modifiée")
        if data.status == "cancelled":
            changes.update({"status": "cancelled", "cancelled_by": "passenger"})
            await notify_users([ride["driver_id"]], "Réservation annulée", f"{full_name(user)} a annulé sa réservation.", "annulation", "/my-rides")
        else:
            if reservation["status"] == "confirmed":
                await ensure_seats(ride, data.seats, ignore_reservation=reservation_id)
            changes.update({"seats": data.seats, "amount": round(data.seats * ride["price"], 2)})
    else:
        raise HTTPException(status_code=400, detail="Aucune modification demandée")
    await database.reservations.update_one({"_id": reservation_id}, {"$set": changes})
    return (await reservations_response([await database.reservations.find_one({"_id": reservation_id})]))[0]


@router.delete("/api/reservations/{reservation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_reservation(reservation_id: str, user: dict = Depends(current_user)) -> None:
    reservation = await database.reservations.find_one({"_id": reservation_id, "passenger_id": user["_id"]})
    if not reservation:
        raise HTTPException(status_code=404, detail="Réservation introuvable")
    if reservation["status"] == "paid":
        raise HTTPException(status_code=409, detail="Une réservation payée ne peut pas être supprimée. Ouvrez un litige si nécessaire.")
    await database.reservations.delete_one({"_id": reservation_id})


@router.post("/api/payments/reservations/{reservation_id}", response_model=PaymentResponse, status_code=status.HTTP_201_CREATED)
async def pay_reservation(reservation_id: str, data: PaymentCreate, user: dict = Depends(current_user)) -> dict:
    reservation = await database.reservations.find_one({"_id": reservation_id, "passenger_id": user["_id"]})
    if not reservation:
        raise HTTPException(status_code=404, detail="Réservation introuvable")
    if reservation["status"] == "paid":
        raise HTTPException(status_code=409, detail="Cette réservation est déjà payée")
    if reservation["status"] != "confirmed":
        raise HTTPException(status_code=409, detail="Le paiement est disponible après confirmation de la réservation")
    if data.method == "card" and not data.card_last4:
        raise HTTPException(status_code=400, detail="Les 4 derniers chiffres de la carte sont requis")
    if data.method == "card" and data.card_last4 == "0000":
        # Carte de test refusée par la passerelle simulée.
        raise HTTPException(status_code=402, detail="Paiement refusé par la banque. Vérifiez votre carte puis réessayez.")
    payment = {
        "_id": str(uuid4()),
        "trip_id": reservation_id,
        "reservation_id": reservation_id,
        "status": "paid",
        "method": data.method,
        "amount": reservation["amount"],
        "created_at": datetime.now(timezone.utc),
    }
    await database.payments.insert_one(payment)
    await database.reservations.update_one({"_id": reservation_id}, {"$set": {"status": "paid", "payment_status": "paid"}})
    return {**payment, "id": payment.pop("_id")}


@router.post("/api/reservations/{reservation_id}/review", status_code=status.HTTP_201_CREATED)
async def review_reservation(reservation_id: str, data: ReviewCreate, user: dict = Depends(current_user)) -> dict:
    reservation = await database.reservations.find_one({"_id": reservation_id, "passenger_id": user["_id"]})
    if not reservation or reservation["status"] not in HOLDING_STATUSES:
        raise HTTPException(status_code=404, detail="Réservation introuvable")
    ride = await get_ride_or_404(reservation["ride_id"])
    if ride["status"] != "completed":
        raise HTTPException(status_code=403, detail="Vous pourrez noter le conducteur une fois le trajet terminé")
    if await database.reviews.find_one({"reservation_id": reservation_id}):
        raise HTTPException(status_code=409, detail="Vous avez déjà noté ce trajet")
    review = {
        "_id": str(uuid4()),
        "reservation_id": reservation_id,
        "ride_id": ride["_id"],
        "driver_id": ride["driver_id"],
        "passenger_id": user["_id"],
        **data.model_dump(),
        "created_at": datetime.now(timezone.utc),
    }
    await database.reviews.insert_one(review)
    return {**review, "id": review.pop("_id")}
