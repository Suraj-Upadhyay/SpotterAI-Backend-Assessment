"""Build data/us_places.csv.gz from the GeoNames US dump.

The fuel price file has no coordinates, only a city and a state for each
truck stop, and the API takes "City, ST" as input. Both are resolved against
this table offline, so the routing API is the only external call a request
makes.

Usage:
    curl -LO https://download.geonames.org/export/dump/US.zip && unzip US.zip
    python scripts/build_places.py US.txt

GeoNames data is CC BY 4.0 (https://www.geonames.org).
"""

import csv
import gzip
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fuelroute.services.places import place_key  # noqa: E402

OUT = ROOT / "data" / "us_places.csv.gz"


def main(src: str) -> None:
    best: dict[tuple[str, str], tuple[int, str, str]] = {}
    # New England towns and NYC boroughs are administrative areas (class A)
    # in GeoNames, not populated places; use them only when no place matches.
    admin: dict[tuple[str, str], tuple[int, str, str]] = {}
    with open(src, encoding="utf-8") as f:
        for line in f:
            col = line.rstrip("\n").split("\t")
            # Feature class P is populated places (cities, towns, villages).
            if col[6] == "P":
                target = best
            elif col[6] == "A" and col[7] in ("ADM2", "ADM3"):
                target = admin
            else:
                continue
            state, population = col[10], int(col[14] or 0)
            for name in {col[1], col[2]}:
                name = re.sub(r"^(Town|City|Borough|Village) of ", "", name)
                key = (place_key(name), state)
                if key[0] and (key not in target or population > target[key][0]):
                    target[key] = (population, col[4], col[5])
    # "New York City" is asked for as "New York": a name without its " City"
    # suffix is a fallback too.
    alias = {
        (key[: -len("city")], state): value
        for (key, state), value in best.items()
        if key.endswith("city") and len(key) > len("city")
    }
    for fallback in (admin, alias):
        for key, value in fallback.items():
            best.setdefault(key, value)

    with gzip.open(OUT, "wt", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["key", "state", "lat", "lon", "population"])
        for (key, state), (pop, lat, lon) in sorted(best.items()):
            w.writerow([key, state, lat, lon, pop])
    print(f"wrote {len(best)} places to {OUT}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "US.txt")
