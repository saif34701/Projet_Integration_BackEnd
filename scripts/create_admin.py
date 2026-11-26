import argparse
import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import database
from app.security import hash_password


async def create_admin(args: argparse.Namespace) -> None:
    email = args.email.lower()
    if await database.users.find_one({"email": email}):
        raise SystemExit("Cet email existe déjà.")
    await database.users.insert_one(
        {
            "_id": str(uuid4()),
            "first_name": args.first_name,
            "last_name": args.last_name,
            "email": email,
            "phone": args.phone,
            "role": "admin",
            "password_hash": hash_password(args.password),
            "created_at": datetime.now(timezone.utc),
        }
    )
    print(f"Administrateur créé : {email}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Créer le premier administrateur COVOIT'ALL")
    parser.add_argument("--first-name", required=True)
    parser.add_argument("--last-name", required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--phone", required=True)
    parser.add_argument("--password", required=True)
    asyncio.run(create_admin(parser.parse_args()))
