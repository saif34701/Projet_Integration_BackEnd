from fastapi import APIRouter, Depends, HTTPException, status

from .db import database
from .dependencies import current_user
from .models import PasswordChange, ProfileUpdate, UserProfile
from .security import hash_password, verify_password
from .serializers import user_response

router = APIRouter(prefix="/api/profile", tags=["Profil"])


@router.get("", response_model=UserProfile)
async def get_profile(user: dict = Depends(current_user)) -> dict:
    return user_response(user)


@router.put("", response_model=UserProfile)
async def update_profile(data: ProfileUpdate, user: dict = Depends(current_user)) -> dict:
    await database.users.update_one(
        {"_id": user["_id"]},
        {"$set": {"first_name": data.first_name.strip(), "last_name": data.last_name.strip(), "phone": data.phone.strip()}},
    )
    updated = await database.users.find_one({"_id": user["_id"]})
    return user_response(updated)


@router.put("/password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(data: PasswordChange, user: dict = Depends(current_user)) -> None:
    if not verify_password(data.current_password, user["password_hash"]):
        raise HTTPException(status_code=400, detail="Le mot de passe actuel est incorrect")
    if data.current_password == data.new_password:
        raise HTTPException(status_code=400, detail="Le nouveau mot de passe doit être différent de l'ancien")
    await database.users.update_one({"_id": user["_id"]}, {"$set": {"password_hash": hash_password(data.new_password)}})
