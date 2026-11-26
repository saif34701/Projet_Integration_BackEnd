from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, HTTPException, status

from .db import database
from .models import LoginRequest, TokenResponse, UserCreate
from .security import create_access_token, hash_password, verify_password
from .serializers import user_response

router = APIRouter(prefix="/api/auth", tags=["Authentification"])


@router.post("/signup", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def signup(data: UserCreate) -> dict:
    email = data.email.lower()
    if await database.users.find_one({"email": email}):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cet email est déjà utilisé")
    user = {
        "_id": str(uuid4()),
        "first_name": data.first_name.strip(),
        "last_name": data.last_name.strip(),
        "email": email,
        "phone": data.phone.strip(),
        "role": data.role.value,
        "driver_status": "pending_documents" if data.role.value == "driver" else None,
        "password_hash": hash_password(data.password),
        "created_at": datetime.now(timezone.utc),
    }
    await database.users.insert_one(user)
    return {"access_token": create_access_token(user["_id"], user["role"]), "user": user_response(user)}


@router.post("/login", response_model=TokenResponse)
async def login(data: LoginRequest) -> dict:
    user = await database.users.find_one({"email": data.email.lower()})
    if not user or not verify_password(data.password, user["password_hash"]):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Email ou mot de passe incorrect")
    if user.get("blocked"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Ce compte est bloqué. Contactez l'administrateur.")
    return {"access_token": create_access_token(user["_id"], user["role"]), "user": user_response(user)}
