"""Offline lookup of US city coordinates by city name and state."""

import csv
import gzip
import re
from dataclasses import dataclass
from functools import lru_cache

from django.conf import settings

STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas",
    "CA": "California", "CO": "Colorado", "CT": "Connecticut",
    "DE": "Delaware", "DC": "District of Columbia", "FL": "Florida",
    "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky",
    "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana",
    "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire",
    "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio",
    "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
    "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
    "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont",
    "VA": "Virginia", "WA": "Washington", "WV": "West Virginia",
    "WI": "Wisconsin", "WY": "Wyoming",
}
_STATE_BY_NAME = {name.lower(): code for code, name in STATES.items()}

# Abbreviations that differ between the fuel file and GeoNames.
_PREFIXES = [
    (r"^(st|ste)\.?\s+", "saint "),
    (r"^ft\.?\s+", "fort "),
    (r"^mt\.?\s+", "mount "),
    (r"^n\.?\s+", "north "),
    (r"^s\.?\s+", "south "),
    (r"^e\.?\s+", "east "),
    (r"^w\.?\s+", "west "),
]


def place_key(name: str) -> str:
    """Normalize a place name so "Mc Calla", "McCalla" and "MC CALLA" match.

    Spaces and punctuation are dropped entirely, which also matches
    "Winston Salem" with "Winston-Salem".
    """
    s = name.lower().strip()
    for pattern, repl in _PREFIXES:
        s = re.sub(pattern, repl, s)
    s = re.sub(r"\b(sainte?|ste?)\b\.?", "saint", s)
    return re.sub(r"[^a-z0-9]", "", s)


def state_code(text: str) -> str | None:
    text = text.strip()
    if text.upper() in STATES:
        return text.upper()
    return _STATE_BY_NAME.get(text.lower())


@lru_cache(maxsize=1)
def _places() -> dict[tuple[str, str], tuple[float, float]]:
    with gzip.open(settings.PLACES_FILE, "rt", encoding="utf-8") as f:
        return {
            (row["key"], row["state"]): (float(row["lat"]), float(row["lon"]))
            for row in csv.DictReader(f)
        }


def find_city(city: str, state: str) -> tuple[float, float] | None:
    return _places().get((place_key(city), state))


@dataclass(frozen=True)
class Location:
    query: str
    lat: float
    lon: float
    label: str


class LocationError(ValueError):
    pass


_LATLON = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")

# Contiguous US plus Alaska. Hawaii can't be reached by road.
_US_BOUNDS = [((24.3, 49.5), (-125.0, -66.8)), ((51.0, 71.5), (-180.0, -129.9))]


def in_us(lat: float, lon: float) -> bool:
    return any(
        lo_lat <= lat <= hi_lat and lo_lon <= lon <= hi_lon
        for (lo_lat, hi_lat), (lo_lon, hi_lon) in _US_BOUNDS
    )


def resolve(query: str) -> Location:
    """Resolve "City, ST", "City, State" or "lat,lon" to a US location."""
    query = (query or "").strip()
    if not query:
        raise LocationError("location is required")

    m = _LATLON.match(query)
    if m:
        lat, lon = float(m[1]), float(m[2])
        if not in_us(lat, lon):
            raise LocationError(f"{query!r} is outside the USA")
        return Location(query, lat, lon, f"{lat:.5f}, {lon:.5f}")

    city, sep, state = query.rpartition(",")
    code = state_code(state) if sep else None
    if not code:
        raise LocationError(
            f"{query!r}: use 'City, ST' (e.g. 'Dallas, TX') or 'lat,lon'"
        )
    coords = find_city(city, code)
    if not coords:
        raise LocationError(f"{query!r}: no US city by that name in {code}")
    return Location(query, coords[0], coords[1], f"{city.strip()}, {code}")
