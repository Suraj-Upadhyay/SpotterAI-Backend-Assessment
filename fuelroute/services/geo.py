"""Small geometry helpers. Coordinates are (lat, lon) in degrees."""

import math

EARTH_RADIUS_MILES = 3958.8
METERS_PER_MILE = 1609.344


def haversine_miles(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_MILES * math.asin(math.sqrt(h))


def decode_polyline(encoded: str, precision: int = 6) -> list[tuple[float, float]]:
    """Decode a Google encoded polyline (OSRM's polyline6 by default)."""
    points, index, lat, lon = [], 0, 0, 0
    factor = 10 ** precision
    while index < len(encoded):
        for axis in (0, 1):
            shift = result = 0
            while True:
                byte = ord(encoded[index]) - 63
                index += 1
                result |= (byte & 0x1F) << shift
                shift += 5
                if byte < 0x20:
                    break
            delta = ~(result >> 1) if result & 1 else result >> 1
            if axis == 0:
                lat += delta
            else:
                lon += delta
        points.append((lat / factor, lon / factor))
    return points


def densify(
    points: list[tuple[float, float]], step_miles: float
) -> tuple[list[tuple[float, float]], list[float]]:
    """Resample a line so no two neighbours are more than step_miles apart.

    Returns the points and each point's distance in miles from the start.
    Long straight stretches of interstate come back from the router as two
    far-apart vertices; resampling lets the station search treat the line as
    a chain of points.
    """
    out, miles = [points[0]], [0.0]
    for prev, cur in zip(points, points[1:]):
        seg = haversine_miles(prev, cur)
        if seg == 0:
            continue
        steps = max(1, math.ceil(seg / step_miles))
        for i in range(1, steps + 1):
            t = i / steps
            out.append((prev[0] + (cur[0] - prev[0]) * t, prev[1] + (cur[1] - prev[1]) * t))
            miles.append(miles[-1] + seg / steps)
    return out, miles
