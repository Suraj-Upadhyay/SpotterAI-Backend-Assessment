"""Cheapest refuelling plan along a fixed route.

Minimises fuel cost plus a fixed cost per stop. Without the stop cost the
cheapest plan tops up a gallon or two at every slightly cheaper station; a
stop cost (time off the road, the detour) trades a few dollars of fuel for
far fewer stops.

The search relies on a result from Khuller, Malekian and Mestre, "To fill or
not to fill: the gas station problem" (2007): some optimal plan, at every
stop, either fills the tank or buys just enough to reach the next stop empty.
So the fuel on arrival at a stop is either zero or a full tank minus the
distance from an earlier stop. A dynamic program over (stop, arrival fuel)
then finds the optimum. At each stop, every option depends on an arrival only
through cost - fuel x price, so one sorted pass per stop covers them all.

Fuel is tracked in miles of range; gallons are miles / mpg.
"""

from dataclasses import dataclass
from typing import Generic, TypeVar

T = TypeVar("T")

EPSILON = 1e-9


@dataclass(frozen=True)
class Stop(Generic[T]):
    mile: float
    price: float  # per gallon
    item: T


@dataclass(frozen=True)
class Purchase(Generic[T]):
    stop: Stop[T]
    gallons: float
    cost: float
    arrival_range_miles: float


class InfeasibleRoute(Exception):
    def __init__(self, gap_start_mile: float, gap_miles: float):
        self.gap_start_mile = gap_start_mile
        self.gap_miles = gap_miles
        super().__init__(
            f"no fuel stop within range after mile {gap_start_mile:.0f} "
            f"(next stop or destination is {gap_miles:.0f} miles away)"
        )


@dataclass
class _Label:
    """One way of arriving at a node: fuel left, cost so far, how we got here."""

    fuel: float
    cost: float  # fuel bought plus stop costs
    prev: "_Label | None" = None
    prev_node: int = -1
    bought: float = 0.0  # range bought at prev_node


def plan(
    stops: list[Stop[T]],
    total_miles: float,
    range_miles: float,
    mpg: float,
    initial_range_miles: float = 0.0,
    stop_cost: float = 0.0,
) -> list[Purchase[T]]:
    """Return the purchases, in route order, for the cheapest trip.

    The vehicle starts at mile 0 with initial_range_miles of fuel and may
    arrive at total_miles empty. Each purchase adds stop_cost to the
    objective; it isn't part of any purchase's cost.
    """
    # Several stations in one town share a mile; only the cheapest matters.
    cheapest: dict[float, Stop[T]] = {}
    for s in stops:
        if 0 <= s.mile < total_miles and (
            s.mile not in cheapest or s.price < cheapest[s.mile].price
        ):
            cheapest[s.mile] = s
    nodes = sorted(cheapest.values(), key=lambda s: s.mile)
    miles = [s.mile for s in nodes] + [total_miles]
    dest = len(nodes)

    labels: list[list[_Label]] = [[] for _ in miles]
    # Arriving with the starting fuel needs no stop.
    for j, mile in enumerate(miles):
        if mile > initial_range_miles + EPSILON:
            break
        labels[j].append(_Label(initial_range_miles - mile, 0.0))

    for i, here in enumerate(nodes):
        arrivals = sorted(labels[i], key=lambda lab: lab.fuel)
        if not arrivals:
            continue
        per_mile = here.price / mpg
        # Buying x miles of range here costs label.cost + x * per_mile, so for
        # a fixed target fuel level the best arrival is the one with the
        # lowest cost - fuel * per_mile. best[k] is that among arrivals[:k+1].
        best, lowest = [], None
        for lab in arrivals:
            if lowest is None or lab.cost - lab.fuel * per_mile < lowest.cost - lowest.fuel * per_mile:
                lowest = lab
            best.append(lowest)

        # Fill the tank, from the best arrival that has room in it.
        with_room = _count_below(arrivals, range_miles)
        filler = best[with_room - 1] if with_room else None

        k = 0  # arrivals[:k] have less fuel than dist
        for j in range(i + 1, dest + 1):
            dist = miles[j] - here.mile
            if dist > range_miles + EPSILON:
                break
            while k < len(arrivals) and arrivals[k].fuel < dist - EPSILON:
                k += 1
            # Buy just enough to arrive at j empty.
            if k:
                lab = best[k - 1]
                labels[j].append(_arrive(lab, i, here, dist - lab.fuel, 0.0, mpg, stop_cost))
            # Fill the tank and arrive at j with what's left. Never worth it
            # for the destination, where leftover fuel is wasted.
            if filler and j < dest:
                labels[j].append(
                    _arrive(filler, i, here, range_miles - filler.fuel, range_miles - dist, mpg, stop_cost)
                )

    if not labels[dest]:
        raise _gap(miles, range_miles, initial_range_miles)
    best = min(labels[dest], key=lambda lab: lab.cost)
    return _purchases(best, nodes, mpg)


def _arrive(label, i, here, bought, fuel_left, mpg, stop_cost) -> _Label:
    cost = label.cost + bought / mpg * here.price + stop_cost
    return _Label(fuel_left, cost, label, i, bought)


def _count_below(arrivals: list[_Label], fuel: float) -> int:
    """How many of the fuel-sorted arrivals have less than fuel."""
    return sum(1 for lab in arrivals if lab.fuel < fuel - EPSILON)


def _purchases(label: _Label, nodes: list[Stop[T]], mpg: float) -> list[Purchase[T]]:
    out = []
    while label.prev is not None:
        stop = nodes[label.prev_node]
        gallons = label.bought / mpg
        out.append(Purchase(stop, gallons, gallons * stop.price, label.prev.fuel))
        label = label.prev
    return out[::-1]


def _gap(miles: list[float], range_miles: float, initial: float) -> InfeasibleRoute:
    """Locate the first stretch longer than the vehicle's range."""
    if miles[0] > initial:
        return InfeasibleRoute(0.0, miles[0])
    for a, b in zip(miles, miles[1:]):
        if b - a > range_miles:
            return InfeasibleRoute(a, b - a)
    return InfeasibleRoute(0.0, miles[-1])
