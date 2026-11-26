import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import database
from app.security import hash_password

async def seed():
    print("=== Nettoyage de la base de données covoitall ===")
    collections = [
        "users",
        "driver_applications",
        "driver_preferences",
        "vehicles",
        "shuttle_drivers",
        "assignments",
        "stops",
        "lines",
        "schedules",
        "rides",
        "reservations",
        "trip_requests",
        "payments",
        "reviews",
        "reports",
        "notifications",
        "positions",
        "services",
        "boardings",
    ]
    for coll in collections:
        await database[coll].delete_many({})
        print(f"  ✓ {coll} réinitialisée")

    print("\n=== Création des utilisateurs ===")
    now = datetime.now(timezone.utc)
    today = datetime.now()

    # 1. Admin
    admin_id = str(uuid4())
    admin_user = {
        "_id": admin_id,
        "first_name": "Admin",
        "last_name": "COVOITALL",
        "email": "admin@example.com",
        "phone": "20111222",
        "role": "admin",
        "password_hash": hash_password("password123"),
        "created_at": now,
    }
    await database.users.insert_one(admin_user)
    print("  ✓ Admin créé : admin@example.com / password123")

    # 2. Approved Driver
    driver_id = str(uuid4())
    driver_user = {
        "_id": driver_id,
        "first_name": "Mohamed",
        "last_name": "Ben Salem",
        "email": "conducteur@example.com",
        "phone": "98123456",
        "role": "driver",
        "driver_status": "approved",
        "password_hash": hash_password("password123"),
        "created_at": now,
    }
    await database.users.insert_one(driver_user)

    # Approved Driver Application
    driver_app_id = str(uuid4())
    await database.driver_applications.insert_one({
        "_id": driver_app_id,
        "user_id": driver_id,
        "status": "approved",
        "submitted_at": now - timedelta(days=5),
        "reviewed_at": now - timedelta(days=4),
        "rejection_reason": None,
        "vehicle": {
            "model": "Peugeot 208",
            "registration": "214 TU 5678",
            "capacity": 4
        },
        "documents": [
            {"id": str(uuid4()), "type": "identity_document", "filename": "cin_mohamed.pdf", "path": ""},
            {"id": str(uuid4()), "type": "driving_license", "filename": "permis_mohamed.pdf", "path": ""},
            {"id": str(uuid4()), "type": "vehicle_registration", "filename": "carte_grise.pdf", "path": ""},
            {"id": str(uuid4()), "type": "insurance", "filename": "attestation_assurance.pdf", "path": ""},
            {"id": str(uuid4()), "type": "vehicle_inspection", "filename": "visite_technique.pdf", "path": ""}
        ]
    })
    await database.driver_preferences.insert_one({
        "_id": driver_id,
        "acceptance_mode": "automatic"
    })
    print("  ✓ Conducteur approuvé créé : conducteur@example.com / password123")

    # 3. Pending Driver
    pending_driver_id = str(uuid4())
    pending_driver_user = {
        "_id": pending_driver_id,
        "first_name": "Karim",
        "last_name": "Mansour",
        "email": "driver.pending@example.com",
        "phone": "97654321",
        "role": "driver",
        "driver_status": "pending",
        "password_hash": hash_password("password123"),
        "created_at": now - timedelta(days=1),
    }
    await database.users.insert_one(pending_driver_user)
    await database.driver_applications.insert_one({
        "_id": str(uuid4()),
        "user_id": pending_driver_id,
        "status": "pending",
        "submitted_at": now - timedelta(hours=12),
        "reviewed_at": None,
        "rejection_reason": None,
        "vehicle": {
            "model": "Volkswagen Golf 7",
            "registration": "198 TU 4321",
            "capacity": 4
        },
        "documents": [
            {"id": str(uuid4()), "type": "identity_document", "filename": "cin_karim.pdf", "path": ""},
            {"id": str(uuid4()), "type": "driving_license", "filename": "permis_karim.pdf", "path": ""},
            {"id": str(uuid4()), "type": "vehicle_registration", "filename": "carte_grise_golf.pdf", "path": ""},
            {"id": str(uuid4()), "type": "insurance", "filename": "assurance_golf.pdf", "path": ""}
        ]
    })
    print("  ✓ Conducteur en attente créé : driver.pending@example.com / password123")

    # 4. Shuttle Driver
    shuttle_user_id = str(uuid4())
    shuttle_user = {
        "_id": shuttle_user_id,
        "first_name": "Youssef",
        "last_name": "Ferchichi",
        "email": "shuttle@example.com",
        "phone": "55443322",
        "role": "shuttle_driver",
        "password_hash": hash_password("password123"),
        "created_at": now,
    }
    await database.users.insert_one(shuttle_user)

    shuttle_driver_id = str(uuid4())
    await database.shuttle_drivers.insert_one({
        "_id": shuttle_driver_id,
        "first_name": "Youssef",
        "last_name": "Ferchichi",
        "phone": "55443322",
        "license_number": "SH-908123",
        "email": "shuttle@example.com",
        "is_available": True,
    })
    print("  ✓ Chauffeur navette créé : shuttle@example.com / password123")

    # 5. Passengers
    passenger1_id = str(uuid4())
    passenger1 = {
        "_id": passenger1_id,
        "first_name": "Sami",
        "last_name": "Trabelsi",
        "email": "passager@example.com",
        "phone": "22334455",
        "role": "passenger",
        "password_hash": hash_password("password123"),
        "created_at": now,
    }
    await database.users.insert_one(passenger1)

    passenger2_id = str(uuid4())
    passenger2 = {
        "_id": passenger2_id,
        "first_name": "Sarah",
        "last_name": "Ben Ammar",
        "email": "sarah@example.com",
        "phone": "29887766",
        "role": "passenger",
        "password_hash": hash_password("password123"),
        "created_at": now,
    }
    await database.users.insert_one(passenger2)
    print("  ✓ Passagers créés : passager@example.com & sarah@example.com / password123")

    print("\n=== Création du réseau de navettes (arrêts & lignes) ===")
    stops_data = [
        {"key": "barcelone", "name": "Gare de Tunis (Place Barcelone)", "address": "Place Barcelone, Centre Ville, Tunis", "latitude": 36.7951, "longitude": 10.1802},
        {"key": "bourguiba", "name": "Avenue Habib Bourguiba", "address": "Av. Habib Bourguiba, Tunis", "latitude": 36.8008, "longitude": 10.1834},
        {"key": "lac1", "name": "Les Berges du Lac 1", "address": "Rue du Lac Windermere, Berges du Lac 1", "latitude": 36.8324, "longitude": 10.2312},
        {"key": "lac2", "name": "Les Berges du Lac 2", "address": "Rue de la Bourse, Berges du Lac 2", "latitude": 36.8456, "longitude": 10.2678},
        {"key": "aeroport", "name": "Aéroport Tunis-Carthage", "address": "Aéroport Tunis-Carthage, Terminal 1", "latitude": 36.8510, "longitude": 10.2272},
        {"key": "marsa", "name": "La Marsa Plage", "address": "Place du Saf-Saf, La Marsa", "latitude": 36.8822, "longitude": 10.3247},
        {"key": "rades", "name": "Radès Médina", "address": "Rue de la République, Radès", "latitude": 36.7681, "longitude": 10.2753},
        {"key": "ezzahra", "name": "Ezzahra Centre", "address": "Avenue 14 Janvier, Ezzahra", "latitude": 36.7441, "longitude": 10.3082},
        {"key": "hammamlif", "name": "Hammam Lif Gare", "address": "Gare SNCFT, Hammam Lif", "latitude": 36.7297, "longitude": 10.3375},
    ]

    stop_ids = {}
    for s in stops_data:
        sid = str(uuid4())
        stop_ids[s["key"]] = sid
        await database.stops.insert_one({
            "_id": sid,
            "name": s["name"],
            "address": s["address"],
            "latitude": s["latitude"],
            "longitude": s["longitude"],
        })
    print(f"  ✓ {len(stops_data)} arrêts créés avec coordonnées précises")

    line1_id = str(uuid4())
    await database.lines.insert_one({
        "_id": line1_id,
        "code": "L101",
        "name": "Navette Tunis Centre → Berges du Lac → La Marsa",
        "stop_ids": [stop_ids["barcelone"], stop_ids["bourguiba"], stop_ids["lac1"], stop_ids["lac2"], stop_ids["marsa"]]
    })

    line2_id = str(uuid4())
    await database.lines.insert_one({
        "_id": line2_id,
        "code": "L202",
        "name": "Navette Banlieue Sud (Tunis → Radès → Ezzahra → Hammam Lif)",
        "stop_ids": [stop_ids["barcelone"], stop_ids["rades"], stop_ids["ezzahra"], stop_ids["hammamlif"]]
    })

    line3_id = str(uuid4())
    await database.lines.insert_one({
        "_id": line3_id,
        "code": "L303",
        "name": "Navette Express Aéroport (Barcelone → Aéroport Tunis-Carthage)",
        "stop_ids": [stop_ids["barcelone"], stop_ids["aeroport"]]
    })
    print("  ✓ 3 lignes créées (L101, L202, L303)")

    weekdays = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi"]
    all_days = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"]

    schedules_data = [
        {"line_id": line1_id, "departure_time": "07:30", "arrival_time": "08:20", "days": weekdays},
        {"line_id": line1_id, "departure_time": "08:30", "arrival_time": "09:20", "days": weekdays},
        {"line_id": line1_id, "departure_time": "12:30", "arrival_time": "13:15", "days": weekdays},
        {"line_id": line1_id, "departure_time": "17:30", "arrival_time": "18:25", "days": weekdays},
        {"line_id": line2_id, "departure_time": "07:15", "arrival_time": "08:05", "days": weekdays},
        {"line_id": line2_id, "departure_time": "17:15", "arrival_time": "18:10", "days": weekdays},
        {"line_id": line3_id, "departure_time": "06:00", "arrival_time": "06:35", "days": all_days},
        {"line_id": line3_id, "departure_time": "12:00", "arrival_time": "12:35", "days": all_days},
        {"line_id": line3_id, "departure_time": "18:00", "arrival_time": "18:35", "days": all_days},
    ]
    for sched in schedules_data:
        await database.schedules.insert_one({"_id": str(uuid4()), **sched})
    print("  ✓ 9 fiches horaires créées")

    print("\n=== Création de la flotte et affectations ===")
    v1_id = str(uuid4())
    await database.vehicles.insert_one({
        "_id": v1_id,
        "model": "Mercedes-Benz Sprinter Minibus",
        "registration": "215 TU 4001",
        "capacity": 25,
        "is_available": True,
    })

    v2_id = str(uuid4())
    await database.vehicles.insert_one({
        "_id": v2_id,
        "model": "Iveco Daily 20 places",
        "registration": "190 TU 8899",
        "capacity": 20,
        "is_available": True,
    })

    v3_id = str(uuid4())
    await database.vehicles.insert_one({
        "_id": v3_id,
        "model": "Ford Transit Minibus",
        "registration": "222 TU 3311",
        "capacity": 18,
        "is_available": True,
    })

    # Affectation de la Ligne 1 au véhicule Mercedes et au chauffeur Youssef
    await database.assignments.insert_one({
        "_id": str(uuid4()),
        "line_id": line1_id,
        "vehicle_id": v1_id,
        "driver_id": shuttle_driver_id,
        "start_date": today.strftime("%Y-%m-%d"),
        "end_date": None,
    })
    print("  ✓ 3 véhicules créés et Ligne L101 affectée à Youssef Ferchichi")

    print("\n=== Création des trajets de covoiturage (conducteur) ===")
    # Ride 1: Aujourd'hui à 15:30
    ride1_id = str(uuid4())
    dep1 = today.replace(hour=15, minute=30, second=0, microsecond=0)
    if dep1 <= datetime.now():
        dep1 += timedelta(days=1)

    await database.rides.insert_one({
        "_id": ride1_id,
        "driver_id": driver_id,
        "origin": "Radès, Ben Arous",
        "destination": "Les Berges du Lac 2, Tunis",
        "departure_at": dep1,
        "seats_total": 4,
        "price": 5.0,
        "ride_type": "ponctuel",
        "recurrence_days": [],
        "acceptance_mode": "automatic",
        "status": "scheduled",
        "created_at": now - timedelta(hours=3),
    })

    # Réservation par Sami sur le Trajet 1
    res1_id = str(uuid4())
    await database.reservations.insert_one({
        "_id": res1_id,
        "ride_id": ride1_id,
        "passenger_id": passenger1_id,
        "seats": 1,
        "amount": 5.0,
        "status": "confirmed",
        "payment_status": "unpaid",
        "created_at": now - timedelta(hours=2),
    })

    # Ride 2: Demain matin 08:30 (Tunis -> Sousse)
    ride2_id = str(uuid4())
    dep2 = (today + timedelta(days=1)).replace(hour=8, minute=30, second=0, microsecond=0)
    await database.rides.insert_one({
        "_id": ride2_id,
        "driver_id": driver_id,
        "origin": "Gare de Tunis, Place Barcelone",
        "destination": "Sousse Centre Ville",
        "departure_at": dep2,
        "seats_total": 4,
        "price": 14.0,
        "ride_type": "ponctuel",
        "recurrence_days": [],
        "acceptance_mode": "automatic",
        "status": "scheduled",
        "created_at": now - timedelta(hours=5),
    })

    # Ride 3: Trajet régulier (Ariana -> La Marsa)
    ride3_id = str(uuid4())
    dep3 = (today + timedelta(days=1)).replace(hour=8, minute=15, second=0, microsecond=0)
    await database.rides.insert_one({
        "_id": ride3_id,
        "driver_id": driver_id,
        "origin": "Ariana Centre",
        "destination": "La Marsa Plage",
        "departure_at": dep3,
        "seats_total": 3,
        "price": 4.5,
        "ride_type": "regulier",
        "recurrence_days": ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi"],
        "acceptance_mode": "manual",
        "status": "scheduled",
        "created_at": now - timedelta(days=1),
    })

    # Ride 4: Demain après-midi (Tunis -> Hammamet)
    ride4_id = str(uuid4())
    dep4 = (today + timedelta(days=1)).replace(hour=16, minute=0, second=0, microsecond=0)
    await database.rides.insert_one({
        "_id": ride4_id,
        "driver_id": driver_id,
        "origin": "Tunis, Passage",
        "destination": "Hammamet Sud",
        "departure_at": dep4,
        "seats_total": 4,
        "price": 10.0,
        "ride_type": "ponctuel",
        "recurrence_days": [],
        "acceptance_mode": "automatic",
        "status": "scheduled",
        "created_at": now - timedelta(hours=6),
    })
    print("  ✓ 4 trajets de covoiturage créés avec réservations actives")

    print("\n=== Création des propositions de trajet direct (passager -> conducteur) ===")
    await database.trip_requests.insert_one({
        "_id": str(uuid4()),
        "driver_id": driver_id,
        "passenger_id": passenger2_id,
        "origin": "La Marsa Plage",
        "destination": "Aéroport Tunis-Carthage",
        "scheduled_at": (today + timedelta(days=1)).replace(hour=14, minute=0, second=0, microsecond=0),
        "estimated_duration_minutes": 25,
        "status": "pending",
        "created_at": now - timedelta(hours=1),
        "reviewed_at": None,
        "estimated_arrival_at": None,
        "payment_status": "unpaid",
    })
    print("  ✓ 1 proposition de trajet direct en attente pour Mohamed Ben Salem")

    print("\n=== Création des avis et signalements ===")
    await database.reviews.insert_one({
        "_id": str(uuid4()),
        "driver_id": driver_id,
        "passenger_id": passenger1_id,
        "rating": 5,
        "comment": "Super trajet ! Conducteur très agréable et ponctuel.",
        "created_at": now - timedelta(days=2),
    })

    await database.reports.insert_one({
        "_id": str(uuid4()),
        "reporter_id": passenger1_id,
        "reported_user_id": pending_driver_id,
        "type": "incident",
        "reason": "Retard de 15 minutes sans prévenir",
        "status": "open",
        "resolution": None,
        "created_at": now - timedelta(days=1),
    })
    print("  ✓ 1 avis 5 étoiles et 1 signalement ouvert pour les tests de modération")

    # Notifications pour l'utilisateur passager
    await database.notifications.insert_one({
        "_id": str(uuid4()),
        "user_id": passenger1_id,
        "title": "Réservation confirmée",
        "message": "Votre réservation pour Radès → Les Berges du Lac est confirmée !",
        "type": "reservation",
        "link": "/my-trips",
        "read": False,
        "created_at": now - timedelta(hours=2),
    })

    print("\n==============================================")
    print("✅ Initialisation terminée avec succès !")
    print("==============================================")

if __name__ == "__main__":
    asyncio.run(seed())
