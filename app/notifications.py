"""Notifications envoyées aux utilisateurs (approche, retard, annulation, réservations)."""
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status

from .db import database
from .dependencies import current_user
from .serializers import entity_response

router = APIRouter(prefix="/api/notifications", tags=["Notifications"])


async def notify_users(user_ids: list[str], title: str, message: str, type_: str, link: str | None = None) -> int:
    unique_ids = list(dict.fromkeys(item for item in user_ids if item))
    if not unique_ids:
        return 0
    now = datetime.now(timezone.utc)
    await database.notifications.insert_many([
        {"_id": str(uuid4()), "user_id": user_id, "title": title, "message": message, "type": type_, "link": link, "read": False, "created_at": now}
        for user_id in unique_ids
    ])
    return len(unique_ids)


async def notify_line_followers(line_id: str, title: str, message: str, type_: str) -> int:
    followers = await database.line_followers.find({"line_id": line_id}).to_list(length=5000)
    return await notify_users([item["user_id"] for item in followers], title, message, type_, f"/schedules?line={line_id}")


@router.get("")
async def list_notifications(user: dict = Depends(current_user)) -> dict:
    items = await database.notifications.find({"user_id": user["_id"]}).sort("created_at", -1).to_list(length=100)
    unread = await database.notifications.count_documents({"user_id": user["_id"], "read": False})
    return {"unread": unread, "items": [entity_response(item) for item in items]}


@router.put("/read-all", status_code=status.HTTP_204_NO_CONTENT)
async def mark_all_read(user: dict = Depends(current_user)) -> None:
    await database.notifications.update_many({"user_id": user["_id"], "read": False}, {"$set": {"read": True}})


@router.put("/{notification_id}/read", status_code=status.HTTP_204_NO_CONTENT)
async def mark_read(notification_id: str, user: dict = Depends(current_user)) -> None:
    result = await database.notifications.update_one({"_id": notification_id, "user_id": user["_id"]}, {"$set": {"read": True}})
    if not result.matched_count:
        raise HTTPException(status_code=404, detail="Notification introuvable")
