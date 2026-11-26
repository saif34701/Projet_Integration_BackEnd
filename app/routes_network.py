from fastapi import APIRouter, Depends, HTTPException, status
from bson import ObjectId
from pymongo import ReturnDocument

from .db import database
from .dependencies import admin_user
from .models import Line, Schedule, ScheduleCreate, Stop
from .serializers import entity_response

router = APIRouter(prefix="/api/network", tags=["Réseau public"])


async def list_entities(collection) -> list[dict]:
    return [entity_response(item) for item in await collection.find().to_list(length=500)]


@router.get("/stops", response_model=list[Stop])
async def list_stops() -> list[dict]:
    return await list_entities(database.stops)


@router.get("/lines", response_model=list[Line])
async def list_lines() -> list[dict]:
    return await list_entities(database.lines)


@router.get("/schedules", response_model=list[Schedule])
async def list_schedules() -> list[dict]:
    return await list_entities(database.schedules)


@router.post("/schedules", response_model=Schedule, status_code=status.HTTP_201_CREATED)
async def create_schedule(data: ScheduleCreate, _: dict = Depends(admin_user)) -> dict:
    document = data.model_dump()
    document["_id"] = str(ObjectId())
    await database.schedules.insert_one(document)
    return entity_response(document)


@router.put("/schedules/{schedule_id}", response_model=Schedule)
async def update_schedule(schedule_id: str, data: ScheduleCreate, _: dict = Depends(admin_user)) -> dict:
    result = await database.schedules.find_one_and_update(
        {"_id": schedule_id},
        {"$set": data.model_dump()},
        return_document=ReturnDocument.AFTER,
    )
    if not result:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Horaire introuvable")
    return entity_response(result)


@router.delete("/schedules/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_schedule(schedule_id: str, _: dict = Depends(admin_user)) -> None:
    result = await database.schedules.delete_one({"_id": schedule_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Horaire introuvable")
