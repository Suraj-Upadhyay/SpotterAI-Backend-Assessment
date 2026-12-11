from rest_framework import serializers

from .services.places import LocationError, resolve


class LocationField(serializers.CharField):
    """Accepts "City, ST", "City, State" or "lat,lon" within the USA."""

    def to_internal_value(self, data):
        try:
            return resolve(super().to_internal_value(data))
        except LocationError as e:
            raise serializers.ValidationError(str(e))


class TripRequestSerializer(serializers.Serializer):
    start = LocationField(help_text="e.g. 'New York, NY' or '40.7128,-74.0060'")
    finish = LocationField(help_text="e.g. 'Los Angeles, CA'")
    stop_cost = serializers.FloatField(
        required=False,
        min_value=0,
        max_value=1000,
        help_text="Optional. Dollars each fuel stop is worth avoiding (default 0, "
        "the cheapest fuel bill). Try 25 for fewer, larger fill-ups.",
    )


def location_data(loc) -> dict:
    return {"query": loc.query, "label": loc.label, "lat": loc.lat, "lon": loc.lon}


def plan_data(plan, stop_cost: float, map_url: str) -> dict:
    from .services.planner import route_geojson

    stops = []
    for n, p in enumerate(plan.purchases, start=1):
        r = p.stop.item
        s = r.station
        stops.append({
            "stop": n,
            "mile": round(p.stop.mile, 1),
            "station": {
                "opis_id": s.opis_id,
                "name": s.name,
                "address": s.address,
                "city": s.city,
                "state": s.state,
                "lat": s.lat,
                "lon": s.lon,
            },
            "price_per_gallon": round(s.price, 3),
            "gallons": round(p.gallons, 2),
            "cost": round(p.cost, 2),
            "range_on_arrival_miles": round(p.arrival_range_miles, 1),
            "off_route_miles": round(r.off_route_miles, 1),
        })

    route = plan.route
    assumptions = [
        "Vehicle: 500-mile range, 10 miles per gallon.",
        "Stops are chosen for the lowest total fuel cost."
        if stop_cost == 0
        else f"Stops are chosen to minimise fuel cost plus ${stop_cost:g} per stop.",
        "Stations are placed at the centre of their city; detours off the "
        "route to reach them are not counted.",
    ]
    if plan.start_station:
        assumptions.append(
            "The vehicle starts empty and fills up at the cheapest station "
            "within 25 miles of the start, so the total covers the whole trip."
        )
    else:
        assumptions.append(
            "No station within 25 miles of the start: the vehicle is assumed "
            "to start with a full tank, which is not counted in the total."
        )

    return {
        "start": location_data(plan.start),
        "finish": location_data(plan.finish),
        "route": {
            "distance_miles": round(route.distance_miles, 1),
            "duration_hours": round(route.duration_hours, 2),
            "polyline6": route.geometry,
            "geojson": route_geojson(route),
        },
        "fuel_stops": stops,
        "summary": {
            "total_fuel_cost": round(plan.total_cost, 2),
            "total_gallons": round(plan.total_gallons, 2),
            "fuel_stops": len(stops),
            "stations_on_route": plan.stations_considered,
        },
        "stop_cost": stop_cost,
        "map_url": map_url,
        "assumptions": assumptions,
    }
