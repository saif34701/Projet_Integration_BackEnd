from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from .db import database
from .dependencies import admin_user
from .models import DriverApplication, DriverApplicationReview
from .serializers import entity_response

router = APIRouter(prefix="/api/admin", tags=["Administration"])


def public_application(application: dict) -> dict:
    response = entity_response(application)
    response["documents"] = [
        {"id": item["id"], "type": item["type"], "filename": item["filename"]}
        for item in response["documents"]
    ]
    return response


@router.get("/driver-applications", response_model=list[DriverApplication])
async def list_driver_applications(_: dict = Depends(admin_user)) -> list[dict]:
    applications = await database.driver_applications.find().sort("submitted_at", -1).to_list(length=500)
    return await applications_with_driver_details(applications)


async def applications_with_driver_details(applications: list[dict]) -> list[dict]:
    users = await database.users.find({"_id": {"$in": [item["user_id"] for item in applications]}}).to_list(length=500)
    users_by_id = {user["_id"]: user for user in users}
    result = []
    for application in applications:
        response = public_application(application)
        driver = users_by_id.get(application["user_id"], {})
        response["driver_name"] = f"{driver.get('first_name', '')} {driver.get('last_name', '')}".strip() or "Chauffeur inconnu"
        response["driver_email"] = driver.get("email", "inconnu@example.com")
        response["driver_phone"] = driver.get("phone", "Non renseigné")
        result.append(response)
    return result


@router.put("/driver-applications/{application_id}", response_model=DriverApplication)
async def review_driver_application(
    application_id: str,
    data: DriverApplicationReview,
    _: dict = Depends(admin_user),
) -> dict:
    application = await database.driver_applications.find_one({"_id": application_id})
    if not application:
        raise HTTPException(status_code=404, detail="Demande chauffeur introuvable")
    if data.status == "rejected" and not data.rejection_reason:
        raise HTTPException(status_code=400, detail="Un motif est obligatoire pour un refus")
    now = datetime.now(timezone.utc)
    await database.driver_applications.update_one(
        {"_id": application_id},
        {"$set": {"status": data.status, "rejection_reason": data.rejection_reason, "reviewed_at": now}},
    )
    await database.users.update_one({"_id": application["user_id"]}, {"$set": {"driver_status": data.status}})
    return (await applications_with_driver_details([
        await database.driver_applications.find_one({"_id": application_id})
    ]))[0]


@router.get("/driver-applications/{application_id}/documents/{document_id}")
async def get_driver_document(
    application_id: str,
    document_id: str,
    _: dict = Depends(admin_user),
) -> FileResponse:
    application = await database.driver_applications.find_one({"_id": application_id})
    if not application:
        raise HTTPException(status_code=404, detail="Demande chauffeur introuvable")
    document = next((item for item in application.get("documents", []) if item["id"] == document_id), None)
    if not document or not Path(document["path"]).is_file():
        raise HTTPException(status_code=404, detail="Document introuvable")
    return FileResponse(document["path"], filename=document["filename"])
