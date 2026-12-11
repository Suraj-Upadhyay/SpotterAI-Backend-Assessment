from django.test import SimpleTestCase

from fuelroute.services.geo import decode_polyline, densify, haversine_miles
from fuelroute.services.places import LocationError, place_key, resolve


class PlaceKeyTests(SimpleTestCase):
    def test_spelling_variants_share_a_key(self):
        for a, b in [
            ("Mc Calla", "McCalla"),
            ("Winston Salem", "Winston-Salem"),
            ("St. Louis", "Saint Louis"),
            ("Sault Ste. Marie", "Sault Sainte Marie"),
            ("Ft Worth", "Fort Worth"),
            ("S Coffeyville", "South Coffeyville"),
        ]:
            self.assertEqual(place_key(a), place_key(b), (a, b))


class ResolveTests(SimpleTestCase):
    def test_city_and_state(self):
        loc = resolve("Dallas, TX")
        self.assertAlmostEqual(loc.lat, 32.78, places=1)
        self.assertAlmostEqual(loc.lon, -96.81, places=1)
        self.assertEqual(loc.label, "Dallas, TX")

    def test_full_state_name_and_city_suffix(self):
        self.assertEqual(resolve("New York, New York").label, "New York, NY")

    def test_coordinates(self):
        loc = resolve("40.7128, -74.0060")
        self.assertEqual((loc.lat, loc.lon), (40.7128, -74.006))

    def test_rejects_places_outside_the_usa(self):
        for query in ["51.5074,-0.1278", "Toronto, ON", "Springfield", "Nowhereville, TX", ""]:
            with self.assertRaises(LocationError, msg=query):
                resolve(query)


class GeoTests(SimpleTestCase):
    def test_haversine(self):
        # New York to Los Angeles is about 2,445 miles as the crow flies.
        self.assertAlmostEqual(haversine_miles((40.7128, -74.006), (34.0522, -118.2437)), 2445, delta=5)

    def test_decode_polyline(self):
        # Google's documented example, at precision 5.
        self.assertEqual(
            decode_polyline("_p~iF~ps|U_ulLnnqC", precision=5),
            [(38.5, -120.2), (40.7, -120.95)],
        )

    def test_densify_keeps_the_length(self):
        pts, miles = densify([(40.0, -100.0), (40.0, -99.0)], step_miles=2)
        self.assertLessEqual(max(b - a for a, b in zip(miles, miles[1:])), 2 + 1e-9)
        self.assertAlmostEqual(miles[-1], haversine_miles((40.0, -100.0), (40.0, -99.0)), places=6)
        self.assertEqual(pts[-1], (40.0, -99.0))
