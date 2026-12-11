from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings

from fuelroute.models import FuelStation
from fuelroute.services import stations
from fuelroute.services.geo import METERS_PER_MILE, haversine_miles

START, FINISH = (35.0, -100.0), (35.0, -88.0)  # ~680 miles due east


def encode_polyline(points, precision=6):
    out, prev = [], (0, 0)
    for lat, lon in points:
        cur = (round(lat * 10**precision), round(lon * 10**precision))
        for delta in (cur[0] - prev[0], cur[1] - prev[1]):
            v = ~(delta << 1) if delta < 0 else delta << 1
            while v >= 0x20:
                out.append(chr((0x20 | (v & 0x1F)) + 63))
                v >>= 5
            out.append(chr(v + 63))
        prev = cur
    return "".join(out)


def fake_route(coords):
    miles = haversine_miles(START, FINISH)
    return {
        "distance": miles * METERS_PER_MILE,
        "duration": miles / 60 * 3600,
        "geometry": encode_polyline([START, FINISH]),
    }


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
    STOP_COST_DOLLARS=0,
)
class RouteApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        # A station every ~100 miles along the route, one cheap one in the middle,
        # and one far off the route that must be ignored.
        rows = [(lon, 3.50) for lon in (-100.0, -98.0, -96.0, -92.0, -90.0)]
        rows += [(-94.0, 2.90)]
        for n, (lon, price) in enumerate(rows):
            FuelStation.objects.create(
                opis_id=n + 1, name=f"STOP {n + 1}", address="I-40", city="Town",
                state="OK", price=price, lat=35.0, lon=lon,
            )
        FuelStation.objects.create(
            opis_id=99, name="FAR AWAY", address="", city="Elsewhere", state="KS",
            price=1.00, lat=38.0, lon=-94.0,
        )

    def setUp(self):
        cache.clear()
        stations.clear_cache()
        patcher = mock.patch("fuelroute.services.routing._fetch", side_effect=fake_route)
        self.fetch = patcher.start()
        self.addCleanup(patcher.stop)

    def get(self, **params):
        return self.client.get("/api/route/", {"start": "35.0,-100.0", "finish": "35.0,-88.0", **params})

    def test_plans_the_cheapest_stops(self):
        resp = self.get()
        self.assertEqual(resp.status_code, 200)
        data = resp.json()

        names = [s["station"]["name"] for s in data["fuel_stops"]]
        self.assertEqual(names[0], "STOP 1")  # fills up at the start
        self.assertIn("STOP 6", names)  # the cheap one mid-route
        self.assertNotIn("FAR AWAY", names)

        total_gallons = data["route"]["distance_miles"] / 10
        self.assertAlmostEqual(data["summary"]["total_gallons"], total_gallons, delta=0.05)
        self.assertAlmostEqual(
            data["summary"]["total_fuel_cost"],
            sum(s["cost"] for s in data["fuel_stops"]),
            delta=0.05,
        )
        self.assertEqual(data["route"]["geojson"]["type"], "LineString")
        self.assertIn("/api/route/map/?", data["map_url"])

    def test_calls_the_router_once_per_trip(self):
        self.get()
        self.get()
        self.client.post("/api/route/", {"start": "35.0,-100.0", "finish": "35.0,-88.0"}, content_type="application/json")
        self.assertEqual(self.fetch.call_count, 1)

    def test_bad_locations_are_400(self):
        resp = self.client.get("/api/route/", {"start": "Paris, France", "finish": "35.0,-88.0"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("start", resp.json())

        resp = self.client.get("/api/route/", {"start": "35.0,-100.0"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("finish", resp.json())

    def test_unreachable_stretch_is_422(self):
        FuelStation.objects.exclude(lon__in=(-100.0,)).delete()
        stations.clear_cache()
        resp = self.get()
        self.assertEqual(resp.status_code, 422)
        self.assertIn("no fuel stop within range", resp.json()["detail"])

    def test_map_page(self):
        resp = self.client.get("/api/route/map/", {"start": "35.0,-100.0", "finish": "35.0,-88.0"})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "leaflet")
        self.assertContains(resp, "STOP 6")


class HomePageTests(TestCase):
    def test_home_page_links_the_api(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "/api/route/map/")
