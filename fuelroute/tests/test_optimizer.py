import itertools
import random

from django.test import SimpleTestCase

from fuelroute.services.optimizer import InfeasibleRoute, Stop, plan

RANGE, MPG = 500, 10


def stops(*pairs):
    return [Stop(mile, price, n) for n, (mile, price) in enumerate(pairs)]


def cost(purchases):
    return sum(p.cost for p in purchases)


def greedy_cost(stops_, total, initial=0.0):
    """Reference: the textbook greedy, which is optimal without a stop cost.

    At each stop, buy just enough to reach the first cheaper stop in range;
    else just enough for the destination if it's in range; else fill up and
    go to the cheapest stop in range. Returns (fuel cost, purchases made).
    """
    s = sorted(((st.mile, st.price) for st in stops_ if st.mile < total))
    if total <= initial:
        return 0.0, 0
    if not s or s[0][0] > initial:
        return None, 0
    i, fuel, spent, bought = 0, initial - s[0][0], 0.0, 0
    while True:
        mile, price = s[i]
        reach = mile + RANGE
        ahead = [j for j in range(i + 1, len(s)) if s[j][0] <= reach]
        cheaper = next((j for j in ahead if s[j][1] < price), None)
        target = s[cheaper][0] if cheaper is not None else total if total <= reach else None
        if target is not None:
            need = target - mile
            if need > fuel + 1e-9:
                spent += (need - fuel) / MPG * price
                bought += 1
                fuel = need
            if cheaper is None:
                return spent, bought
            fuel -= need
            i = cheaper
            continue
        if not ahead:
            return None, 0
        if RANGE > fuel + 1e-9:
            spent += (RANGE - fuel) / MPG * price
            bought += 1
        nxt = min(ahead, key=lambda j: (s[j][1], -s[j][0]))
        fuel = RANGE - (s[nxt][0] - mile)
        i = nxt


class PlanTests(SimpleTestCase):
    def test_short_trip_buys_only_what_it_needs(self):
        p = plan(stops((0, 3.0)), total_miles=200, range_miles=RANGE, mpg=MPG)
        self.assertEqual(len(p), 1)
        self.assertAlmostEqual(p[0].gallons, 20)
        self.assertAlmostEqual(p[0].cost, 60)

    def test_buys_just_enough_to_reach_a_cheaper_stop(self):
        p = plan(stops((0, 4.0), (100, 3.0)), total_miles=400, range_miles=RANGE, mpg=MPG)
        self.assertEqual([(x.stop.mile, round(x.gallons, 6)) for x in p], [(0, 10), (100, 30)])
        self.assertAlmostEqual(cost(p), 10 * 4 + 30 * 3)

    def test_fills_up_when_the_next_stops_cost_more(self):
        p = plan(stops((0, 3.0), (450, 4.0)), total_miles=700, range_miles=RANGE, mpg=MPG)
        self.assertEqual([(x.stop.mile, round(x.gallons, 6)) for x in p], [(0, 50), (450, 20)])

    def test_gap_longer_than_the_range_is_infeasible(self):
        with self.assertRaises(InfeasibleRoute) as ctx:
            plan(stops((0, 3.0), (300, 3.0)), total_miles=900, range_miles=RANGE, mpg=MPG)
        self.assertEqual(ctx.exception.gap_start_mile, 300)

    def test_no_station_at_the_start_with_an_empty_tank(self):
        with self.assertRaises(InfeasibleRoute):
            plan(stops((50, 3.0)), total_miles=300, range_miles=RANGE, mpg=MPG)

    def test_starting_fuel_covers_a_short_trip(self):
        self.assertEqual(plan([], total_miles=300, range_miles=RANGE, mpg=MPG, initial_range_miles=500), [])

    def test_stop_cost_skips_small_top_ups(self):
        # Mile 250 is 1 cent cheaper: worth a stop only when stops are free.
        s = stops((0, 3.00), (250, 2.99))
        self.assertEqual(len(plan(s, 450, RANGE, MPG, stop_cost=0)), 2)
        p = plan(s, 450, RANGE, MPG, stop_cost=5)
        self.assertEqual(len(p), 1)
        self.assertAlmostEqual(p[0].gallons, 45)

    def test_matches_the_greedy_optimum_without_stop_cost(self):
        rng = random.Random(42)
        for _ in range(1500):
            total = rng.uniform(50, 2500)
            miles = sorted([0.0] + [rng.uniform(0, total) for _ in range(rng.randint(1, 60))])
            s = [Stop(m, round(rng.uniform(2.5, 4.5), 3), n) for n, m in enumerate(miles)]
            initial = rng.choice([0.0, 500.0, rng.uniform(0, 500)])
            expected, _ = greedy_cost(s, total, initial)
            if expected is None:
                with self.assertRaises(InfeasibleRoute):
                    plan(s, total, RANGE, MPG, initial)
                continue
            got = plan(s, total, RANGE, MPG, initial)
            self.assertAlmostEqual(cost(got), expected, places=6)
            self.assert_drivable(got, total, initial)

    def test_matches_brute_force_with_stop_cost(self):
        # The best plan through a fixed set of stops is the greedy over just
        # those stops, so trying every subset gives the true optimum.
        rng = random.Random(7)
        for _ in range(200):
            total = rng.uniform(300, 1500)
            miles = sorted([0.0] + [rng.uniform(0, total) for _ in range(rng.randint(1, 8))])
            s = [Stop(m, round(rng.uniform(2.5, 4.5), 3), n) for n, m in enumerate(miles)]
            stop_cost = rng.choice([5.0, 25.0, 60.0])
            best = None
            for k in range(1, len(s) + 1):
                for subset in itertools.combinations(s, k):
                    fuel, bought = greedy_cost(subset, total)
                    if fuel is not None:
                        value = fuel + stop_cost * bought
                        best = value if best is None else min(best, value)
            if best is None:
                continue
            got = plan(s, total, RANGE, MPG, stop_cost=stop_cost)
            self.assertAlmostEqual(cost(got) + stop_cost * len(got), best, places=6)
            self.assert_drivable(got, total, 0.0)

    def assert_drivable(self, purchases, total, initial):
        fuel, at = initial, 0.0
        for p in purchases:
            fuel -= p.stop.mile - at
            at = p.stop.mile
            self.assertGreaterEqual(fuel, -1e-6)
            self.assertAlmostEqual(fuel, p.arrival_range_miles, places=6)
            fuel += p.gallons * MPG
            self.assertLessEqual(fuel, RANGE + 1e-6)
        self.assertGreaterEqual(fuel - (total - at), -1e-6)
