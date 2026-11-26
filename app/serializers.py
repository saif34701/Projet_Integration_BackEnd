def user_response(user: dict) -> dict:
    return {
        "id": user["_id"],
        "first_name": user["first_name"],
        "last_name": user["last_name"],
        "email": user["email"],
        "phone": user["phone"],
        "role": user["role"],
        "driver_status": user.get("driver_status"),
        "created_at": user["created_at"],
    }


def entity_response(entity: dict) -> dict:
    return {**entity, "id": entity.pop("_id")}
