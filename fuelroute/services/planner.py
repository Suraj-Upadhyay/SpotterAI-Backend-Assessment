"""Plan a trip: route, candidate stations, cheapest purchases."""

from dataclasses import dataclass

from django.conf import settings

from . import optimizer, routing, stations
from .geo import densify, haversine_miles
from .places import Location

SAMPLE_STEP_MILES = 2.0  # route resolution for the station search
GEOJSON_STEP_MILES = 0.5  # route resolution returned to the client


@dataclass
class TripPlan:
    start: Location
    finish: Location
    route: routing.Route
    purchases: list[optimizer.Purchase[stations.StationOnRoute]]
    stations_considered: int
    start_station: stations.StationOnRoute | None

    @property
    def total_gallons(self) -> float:
        return sum(p.gallons for p in self.purchases)

    @property
    def total_cost(self) -> float:
        return sum(p.cost for p in self.purchases)


def plan_trip(start: Location, finish: Location, stop_cost: float) -> TripPlan:
    route = routing.get_route((start.lat, start.lon), (finish.lat, finish.lon))
    points, miles = densify(route.points, SAMPLE_STEP_MILES)

    # The router's distance follows the road; ours follows the decoded line.
    # Scale ours so stop positions agree with the reported trip length.
    scale = route.distance_miles / miles[-1] if miles[-1] else 1.0
    miles = [m * scale for m in miles]

    index = stations.get_index()
    on_route = index.near_route(points, miles, settings.STATION_CORRIDOR_MILES)

    # The vehicle starts empty and fills up before leaving, at the cheapest
    # station near the start, so the cost covers every gallon of the trip.
    start_station = _start_station(index, start)
    stops = [optimizer.Stop(r.mile, r.station.price, r) for r in on_route]
    initial_range = 0.0
    if start_station:
        stops.insert(0, optimizer.Stop(0.0, start_station.station.price, start_station))
    else:
        initial_range = settings.VEHICLE_RANGE_MILES  # nowhere to fill; assume full

    purchases = optimizer.plan(
        stops,
        total_miles=route.distance_miles,
        range_miles=settings.VEHICLE_RANGE_MILES,
        mpg=settings.VEHICLE_MPG,
        initial_range_miles=initial_range,
        stop_cost=stop_cost,
    )
    return TripPlan(start, finish, route, purchases, len(on_route), start_station)


def _start_station(
    index: stations.StationIndex, start: Location
) -> stations.StationOnRoute | None:
    """The cheapest station within START_STATION_RADIUS_MILES of the start."""
    best = None
    for s in index.stations:
        off = haversine_miles((start.lat, start.lon), (s.lat, s.lon))
        if off <= settings.START_STATION_RADIUS_MILES and (
            best is None or s.price < best.station.price
        ):
            best = stations.StationOnRoute(s, 0.0, off)
    return best


def route_geojson(route: routing.Route) -> dict:
    """The route as a GeoJSON LineString, thinned to one point per half mile."""
    coords = [route.points[0]]
    for p in route.points[1:-1]:
        if haversine_miles(coords[-1], p) >= GEOJSON_STEP_MILES:
            coords.append(p)
    coords.append(route.points[-1])
    return {
        "type": "LineString",
        "coordinates": [[round(lon, 5), round(lat, 5)] for lat, lon in coords],
    }
