"""Calculs géographiques : arrêts à proximité et estimation des temps d'attente."""
from math import asin, cos, radians, sin, sqrt

AVERAGE_SHUTTLE_SPEED_KMH = 25.0


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    lat1, lon1, lat2, lon2 = map(radians, (lat1, lon1, lat2, lon2))
    a = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * asin(sqrt(a))


def minutes_for_distance(distance_km: float) -> float:
    return distance_km / AVERAGE_SHUTTLE_SPEED_KMH * 60
