"""Driving routes from OSRM (https://project-osrm.org).

The public demo server needs no API key. One request returns the distance,
duration and full geometry, which is everything the planner needs, and
results are cached so the same trip never calls the router twice.
"""

import hashlib
from dataclasses import dataclass

import requests
from django.conf import settings
from django.core.cache import cache

from .geo import METERS_PER_MILE, decode_polyline


@dataclass(frozen=True)
class Route:
    distance_miles: float
    duration_hours: float
    geometry: str  # polyline6
    points: list[tuple[float, float]]


class RoutingError(Exception):
    pass


class NoRouteError(RoutingError):
    pass


def get_route(start: tuple[float, float], finish: tuple[float, float]) -> Route:
    # ~11 m of rounding: the same trip asked twice hits the cache.
    coords = f"{start[1]:.4f},{start[0]:.4f};{finish[1]:.4f},{finish[0]:.4f}"
    key = "osrm:" + hashlib.sha1(coords.encode()).hexdigest()
    data = cache.get(key)
    if data is None:
        data = _fetch(coords)
        cache.set(key, data)
    return Route(
        distance_miles=data["distance"] / METERS_PER_MILE,
        duration_hours=data["duration"] / 3600,
        geometry=data["geometry"],
        points=decode_polyline(data["geometry"]),
    )


def _fetch(coords: str) -> dict:
    url = f"{settings.OSRM_URL}/route/v1/driving/{coords}"
    params = {"overview": "full", "geometries": "polyline6", "steps": "false"}
    try:
        resp = requests.get(url, params=params, timeout=settings.OSRM_TIMEOUT_SECONDS)
    except requests.RequestException as e:
        raise RoutingError(f"routing service unreachable: {e}") from e

    try:
        body = resp.json()
    except ValueError:
        raise RoutingError(f"routing service returned HTTP {resp.status_code}")
    if body.get("code") in ("NoRoute", "NoSegment"):
        raise NoRouteError("no drivable route between these locations")
    if resp.status_code != 200 or body.get("code") != "Ok":
        raise RoutingError(f"routing service error: {body.get('message') or body.get('code')}")

    route = body["routes"][0]
    return {
        "distance": route["distance"],
        "duration": route["duration"],
        "geometry": route["geometry"],
    }
