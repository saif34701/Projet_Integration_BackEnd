"""Modération (US 18) et statistiques du réseau (US 27) pour l'administrateur."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query

from .db import database
from .dependencies import admin_user
from .models import ReportUpdate
from .notifications import notify_users
from .serializers import user_response

router = APIRouter(prefix="/api/admin", tags=["Modération et statistiques"])


# --- Modération ---

@router.get("/users")
async def list_users(_: dict = Depends(admin_user)) -> list[dict]:
    users = await database.users.find({"role": {"$ne": "admin"}}).sort("created_at", -1).to_list(length=1000)
    reports = defaultdict(int)
    async for report in database.reports.find({"reported_user_id": {"$ne": None}}):
        reports[report["reported_user_id"]] += 1
    return [{**user_response(user), "blocked": bool(user.get("blocked")), "reports_count": reports[user["_id"]]} for user in users]


@router.put("/users/{user_id}/unblock")
async def unblock_user(user_id: str, _: dict = Depends(admin_user)) -> dict:
    result = await database.users.update_one({"_id": user_id, "role": {"$ne": "admin"}}, {"$set": {"blocked": False}})
    if not result.matched_count:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable")
    return {"status": "active", "user_id": user_id}


@router.get("/reports/details")
async def list_reports_with_users(_: dict = Depends(admin_user)) -> list[dict]:
    reports = await database.reports.find().sort("created_at", -1).to_list(length=500)
    ids = {item.get("reporter_id") for item in reports} | {item.get("reported_user_id") for item in reports}
    users = {user["_id"]: user for user in await database.users.find({"_id": {"$in": [i for i in ids if i]}}).to_list(length=1000)}

    def describe(user_id: str | None) -> dict | None:
        user = users.get(user_id)
        if not user:
            return None
        return {"id": user["_id"], "name": f"{user['first_name']} {user['last_name']}", "email": user["email"], "role": user["role"], "blocked": bool(user.get("blocked"))}

    return [{
        **{key: value for key, value in item.items() if key != "_id"},
        "id": item["_id"],
        "type": item.get("type", "incident"),
        "reporter": describe(item.get("reporter_id")),
        "reported_user": describe(item.get("reported_user_id")),
    } for item in reports]


@router.put("/reports/{report_id}")
async def update_report(report_id: str, data: ReportUpdate, _: dict = Depends(admin_user)) -> dict:
    report = await database.reports.find_one({"_id": report_id})
    if not report:
        raise HTTPException(status_code=404, detail="Signalement introuvable")
    changes = {"status": data.status, "resolution": data.resolution, "closed_at": datetime.now(timezone.utc) if data.status == "closed" else None}
    await database.reports.update_one({"_id": report_id}, {"$set": changes})
    if data.status == "closed":
        await notify_users([report.get("reporter_id")], "Signalement traité", data.resolution or "Votre signalement a été traité par l'administrateur.", "moderation")
    return {**report, **changes, "id": report.pop("_id")}


# --- Statistiques ---

def period_bounds(start: str | None, end: str | None) -> tuple[datetime, datetime]:
    end_date = datetime.strptime(end, "%Y-%m-%d") + timedelta(days=1) if end else datetime.now() + timedelta(days=1)
    start_date = datetime.strptime(start, "%Y-%m-%d") if start else end_date - timedelta(days=31)
    if start_date >= end_date:
        raise HTTPException(status_code=400, detail="La date de début doit précéder la date de fin")
    return start_date, end_date


@router.get("/statistics")
async def statistics(
    start: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    end: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    _: dict = Depends(admin_user),
) -> dict:
    start_date, end_date = period_bounds(start, end)
    # Les dates sont stockées en UTC ; on compare avec des bornes UTC naïves (format MongoDB).
    utc_start = start_date.astimezone(timezone.utc).replace(tzinfo=None)
    utc_end = end_date.astimezone(timezone.utc).replace(tzinfo=None)
    created_in_period = {"created_at": {"$gte": utc_start, "$lt": utc_end}}

    # Taux de remplissage des navettes : embarquements / capacité, par service puis moyenne par ligne.
    lines = {item["_id"]: item for item in await database.lines.find().to_list(length=500)}
    vehicles = {item["_id"]: item for item in await database.vehicles.find().to_list(length=500)}
    services = await database.services.find({"started_at": {"$gte": utc_start, "$lt": utc_end}}).to_list(length=5000)
    boardings_by_service = defaultdict(int)
    async for boarding in database.boardings.find({"service_id": {"$in": [s["_id"] for s in services]}}):
        boardings_by_service[boarding["service_id"]] += 1
    per_line: dict[str, dict] = {}
    for service in services:
        capacity = vehicles.get(service["vehicle_id"], {}).get("capacity") or 0
        stats = per_line.setdefault(service["line_id"], {"services": 0, "passengers": 0, "rates": []})
        stats["services"] += 1
        stats["passengers"] += boardings_by_service[service["_id"]]
        if capacity:
            stats["rates"].append(min(boardings_by_service[service["_id"]] / capacity, 1))
    shuttle_fill = sorted([
        {
            "line_id": line_id,
            "line_name": lines.get(line_id, {}).get("name", "Ligne supprimée"),
            "line_code": lines.get(line_id, {}).get("code", "?"),
            "services": stats["services"],
            "passengers": stats["passengers"],
            "fill_rate": round(sum(stats["rates"]) / len(stats["rates"]) * 100) if stats["rates"] else 0,
        }
        for line_id, stats in per_line.items()
    ], key=lambda item: -item["fill_rate"])

    # Trajets de covoiturage les plus demandés : réservations + demandes directes, groupées par itinéraire.
    routes: dict[tuple[str, str], dict] = {}

    def add_route(origin: str, destination: str, seats: int, revenue: float) -> None:
        key = (origin.strip().title(), destination.strip().title())
        item = routes.setdefault(key, {"origin": key[0], "destination": key[1], "requests": 0, "seats": 0, "revenue": 0.0})
        item["requests"] += 1
        item["seats"] += seats
        item["revenue"] += revenue

    reservations = await database.reservations.find(created_in_period).to_list(length=10000)
    rides = {item["_id"]: item for item in await database.rides.find({"_id": {"$in": list({r["ride_id"] for r in reservations})}}).to_list(length=5000)}
    for reservation in reservations:
        ride = rides.get(reservation["ride_id"])
        if ride:
            add_route(ride["origin"], ride["destination"], reservation["seats"], reservation["amount"] if reservation["status"] == "paid" else 0)
    async for trip in database.trip_requests.find(created_in_period):
        add_route(trip["origin"], trip["destination"], 1, 0)
    top_routes = sorted(routes.values(), key=lambda item: (-item["requests"], -item["seats"]))[:10]
    for item in top_routes:
        item["revenue"] = round(item["revenue"], 2)

    # Taux de remplissage des trajets de covoiturage publiés sur la période.
    period_rides = await database.rides.find({"departure_at": {"$gte": start_date, "$lt": end_date}, "status": {"$ne": "cancelled"}}).to_list(length=5000)
    offered = sum(item["seats_total"] for item in period_rides)
    reserved = 0
    async for reservation in database.reservations.find({"ride_id": {"$in": [r["_id"] for r in period_rides]}, "status": {"$in": ["confirmed", "paid"]}}):
        reserved += reservation["seats"]

    daily = defaultdict(int)
    for reservation in reservations:
        daily[(reservation["created_at"].replace(tzinfo=timezone.utc).astimezone().date()).isoformat()] += 1
    payments = await database.payments.find(created_in_period).to_list(length=10000)
    incidents = defaultdict(int)
    async for incident in database.incidents.find(created_in_period):
        incidents[incident["type"]] += 1
    users_by_role = defaultdict(int)
    async for user in database.users.find({}, {"role": 1}):
        users_by_role[user["role"]] += 1

    return {
        "period": {"start": start_date.date().isoformat(), "end": (end_date - timedelta(days=1)).date().isoformat()},
        "totals": {
            "users": dict(users_by_role),
            "rides_published": len(period_rides),
            "reservations": len(reservations),
            "shuttle_services": len(services),
            "shuttle_passengers": sum(boardings_by_service.values()),
            "revenue": round(sum(item["amount"] for item in payments), 2),
            "carpool_fill_rate": round(reserved / offered * 100) if offered else 0,
            "open_reports": await database.reports.count_documents({"status": "open"}),
        },
        "shuttle_fill_rates": shuttle_fill,
        "top_routes": top_routes,
        "reservations_per_day": [{"date": day, "count": count} for day, count in sorted(daily.items())],
        "incidents_by_type": dict(incidents),
    }
