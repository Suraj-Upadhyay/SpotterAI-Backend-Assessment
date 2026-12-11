"""In-memory spatial index of fuel stations.

About 6,500 stations fit comfortably in memory. They're loaded from the
database once per process and bucketed into a lat/lon grid, so finding the
stations near a route never touches the database.
"""

import math
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache

from .geo import EARTH_RADIUS_MILES

MILES_PER_DEGREE = math.radians(1) * EARTH_RADIUS_MILES
CELL_DEGREES = 0.25  # ~17 miles of latitude; must exceed the corridor width


@dataclass(frozen=True)
class Station:
    id: int
    opis_id: int
    name: str
    address: str
    city: str
    state: str
    price: float
    lat: float
    lon: float


@dataclass(frozen=True)
class StationOnRoute:
    station: Station
    mile: float  # distance along the route to the point nearest the station
    off_route_miles: float


def _cell(lat: float, lon: float) -> tuple[int, int]:
    return math.floor(lat / CELL_DEGREES), math.floor(lon / CELL_DEGREES)


class StationIndex:
    def __init__(self, stations: list[Station]):
        self.stations = stations
        self.grid: dict[tuple[int, int], list[Station]] = defaultdict(list)
        for s in stations:
            self.grid[_cell(s.lat, s.lon)].append(s)

    def __len__(self) -> int:
        return len(self.stations)

    def near_route(
        self,
        points: list[tuple[float, float]],
        miles: list[float],
        corridor_miles: float,
    ) -> list[StationOnRoute]:
        """Stations within corridor_miles of the route, sorted by route mile.

        points must be densely sampled (see geo.densify), so the nearest
        sample stands in for the nearest point on the line.
        """
        # Over a corridor a few miles wide the earth is flat enough: compare
        # squared distances in miles from an equirectangular projection.
        limit = corridor_miles ** 2
        best: dict[int, tuple[float, float]] = {}  # station id -> (off², mile)
        for (lat, lon), mile in zip(points, miles):
            kx = MILES_PER_DEGREE * math.cos(math.radians(lat))
            row, col = _cell(lat, lon)
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    for s in self.grid.get((row + dr, col + dc), ()):
                        dy = (s.lat - lat) * MILES_PER_DEGREE
                        dx = (s.lon - lon) * kx
                        off = dx * dx + dy * dy
                        if off <= limit and (s.id not in best or off < best[s.id][0]):
                            best[s.id] = (off, mile)
        by_id = {s.id: s for s in self.stations}
        found = [
            StationOnRoute(by_id[sid], mile, math.sqrt(off))
            for sid, (off, mile) in best.items()
        ]
        found.sort(key=lambda r: (r.mile, r.station.price))
        return found


@lru_cache(maxsize=1)
def get_index() -> StationIndex:
    from fuelroute.models import FuelStation

    rows = FuelStation.objects.values_list(
        "id", "opis_id", "name", "address", "city", "state", "price", "lat", "lon"
    )
    return StationIndex([
        Station(id, opis, name, addr, city, state, float(price), lat, lon)
        for id, opis, name, addr, city, state, price, lat, lon in rows
    ])


def clear_cache() -> None:
    get_index.cache_clear()
