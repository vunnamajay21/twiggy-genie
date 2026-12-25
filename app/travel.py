"""Delivery time: how long a dish takes to cook plus how long it takes to arrive."""

from math import asin, ceil, cos, radians, sin, sqrt

EARTH_RADIUS_KM = 6371
ROAD_FACTOR = 1.3  # roads are longer than a straight line
SPEED_KMPH = 25  # a scooter in city traffic


def distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Straight-line distance between two points on Earth (the haversine formula)."""
    lat1, lng1, lat2, lng2 = map(radians, (lat1, lng1, lat2, lng2))
    a = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lng2 - lng1) / 2) ** 2
    return 2 * EARTH_RADIUS_KM * asin(sqrt(a))


def travel_minutes(lat1: float, lng1: float, lat2: float, lng2: float) -> int:
    """Rounded up, so we never promise a faster delivery than we expect."""
    road_km = distance_km(lat1, lng1, lat2, lng2) * ROAD_FACTOR
    return ceil(road_km / SPEED_KMPH * 60)
