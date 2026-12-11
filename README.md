# Fuel Route API

A Django REST API that takes a start and a finish anywhere in the USA and
returns the driving route, where to fuel up along it, and what the fuel costs.
The vehicle has a 500-mile range and does 10 miles per gallon. Prices come from
the supplied OPIS truck-stop file.

```
GET /api/route/?start=New York, NY&finish=Los Angeles, CA
```

New York to Los Angeles is 2,794 miles and costs $847.13 in fuel at the
cheapest stations along the way. A new route takes about 1 s, nearly all of it
the one routing call; a route asked for before returns in about 150 ms.

## Contents

- [What the brief asked for](#what-the-brief-asked-for)
- [Running it](#running-it)
- [API](#api)
- [How it works](#how-it-works)
- [Design decisions](#design-decisions)
- [Assumptions](#assumptions)
- [Tests](#tests)
- [Project structure](#project-structure)
- [What I'd do next](#what-id-do-next)
- [AI usage](#ai-usage)

## What the brief asked for

| Requirement | Where it's met |
|---|---|
| Django, latest stable | Django 6.1.4 with Django REST Framework 3.18 |
| Start and finish within the USA | `start` and `finish` take `"City, ST"`, `"City, State"` or `"lat,lon"`; anything outside the USA is a 400 |
| A map of the route | `route.geojson` and `route.polyline6` in the JSON, plus `map_url`, an HTML page drawing the route and the stops |
| Optimal fuel stops, cost-effective by price | An exact optimiser, not a heuristic: the lowest possible fuel bill for the route ([below](#choosing-the-stops)) |
| 500-mile range, multiple stops | The plan never lets the tank run dry; a 2,794-mile trip gets as many stops as the prices make worth it |
| Total money spent on fuel at 10 mpg | `summary.total_fuel_cost`, with gallons and cost per stop |
| Fuel prices from the given file | `load_stations` loads it into the database once |
| A free map and routing API, called as little as possible, ideally once | OSRM's public server: **exactly one call per new trip**, cached, so a repeat or its map page makes none |
| Return results quickly | Geocoding and station lookup run locally in memory; about 150 ms for a cross-country route once the route is cached |

## Running it

Requires Python 3.12+.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py load_stations      # loads data/fuel-prices.csv (about 1 s)
python manage.py runserver
```

Open http://127.0.0.1:8000 for a form that shows any trip on the map or as
JSON, or import `fuel-route.postman_collection.json` into Postman and set
`base` to the server's address.

Settings that can come from the environment: `DJANGO_SECRET_KEY`,
`DJANGO_DEBUG` and `DJANGO_ALLOWED_HOSTS`. The vehicle, the corridor width and
the routing server are plain settings in `config/settings.py`.

## API

`GET /api/route/` with query parameters, or `POST /api/route/` with the same
fields as JSON.

| Field | |
|---|---|
| `start`, `finish` | `"City, ST"`, `"City, State"` or `"lat,lon"`, within the USA |
| `stop_cost` | Optional, dollars, 0–1000, default 0. What one fuel stop is worth avoiding ([below](#fewer-stops-stop_cost)). |

Response (trimmed):

```json
{
  "start": {"query": "New York, NY", "label": "New York, NY", "lat": 40.71427, "lon": -74.00597},
  "finish": {"query": "Los Angeles, CA", "label": "Los Angeles, CA", "lat": 34.05223, "lon": -118.24368},
  "route": {
    "distance_miles": 2793.9,
    "duration_hours": 49.78,
    "polyline6": "...",
    "geojson": {"type": "LineString", "coordinates": [[-74.00597, 40.71427], "..."]}
  },
  "fuel_stops": [
    {
      "stop": 1,
      "mile": 0.0,
      "station": {"opis_id": 52322, "name": "BOLLA MARKET", "address": "I-95, EXIT 13", "city": "Elizabeth", "state": "NJ", "lat": 40.66399, "lon": -74.2107},
      "price_per_gallon": 3.099,
      "gallons": 6.44,
      "cost": 19.95,
      "range_on_arrival_miles": 0.0,
      "off_route_miles": 11.3
    }
  ],
  "summary": {"total_fuel_cost": 847.13, "total_gallons": 279.39, "fuel_stops": 20, "stations_on_route": 459},
  "stop_cost": 0,
  "map_url": "http://127.0.0.1:8000/api/route/map/?start=New+York%2C+NY&finish=Los+Angeles%2C+CA&stop_cost=0",
  "assumptions": ["..."]
}
```

`GET /api/route/map/` takes the same parameters and returns the plan as an
HTML page: the route, the start, the finish and each stop on a Leaflet map
(Esri World Street Map tiles), with the cost breakdown beside it. It's drawn
from the same cached route, so it costs no extra routing call.

| Status | When |
|---|---|
| `400` | A location is missing, unrecognised or outside the USA, or `stop_cost` is out of range |
| `422` | There's no road route, or a stretch of the route is longer than 500 miles without a station |
| `502` | The routing service failed or timed out |

## How it works

### One external call per route

The routing API is [OSRM](https://project-osrm.org)'s public server. It's
free, needs no key, and one request returns the distance, duration and full
geometry. The response is cached by coordinates for 24 hours, so asking for the
same trip again, or opening its map, makes no external call at all.

Everything else runs locally:

- **Geocoding.** The fuel file has no coordinates, only highway-exit addresses
  ("I-44, EXIT 283 & US-69") with a city and a state. Stations and
  `"City, ST"` inputs are both resolved against `data/us_places.csv.gz`, a
  2.4 MB table of US places built from [GeoNames](https://www.geonames.org)
  (CC BY 4.0) by `scripts/build_places.py`. It matches 99.9% of the US rows in
  the fuel file. A geocoding API would have meant two more calls per request
  and thousands more at load time.
- **Stations.** `load_stations` reads the CSV into the database once. At
  runtime the 6,616 US stations sit in an in-memory grid of 0.25° cells, so
  finding the ones near a route never touches the database.

### Stations along the route

The route geometry is resampled every 2 miles. For each sample, the planner
checks the neighbouring grid cells for stations within 10 miles, and places
each station at the route mile of its nearest sample. A cross-country route has
400–450 candidate stations.

### Choosing the stops

The vehicle starts empty and fills up at the cheapest station within 25 miles
of the start, so the total covers every gallon of the trip. It may arrive at the
destination empty.

By default the plan has the lowest possible fuel bill. The optimiser rests on a
result from Khuller, Malekian and Mestre, *To fill or not to fill: the gas
station problem* (2007): some optimal plan, at every stop, either fills the tank
or buys just enough to reach the next stop empty. So the fuel on arrival at any
station is either zero or "a full tank minus the distance from an earlier
stop", a small set of values. A dynamic program over (station, fuel on arrival)
then finds the optimum exactly. Every option at a station depends on an arrival
only through `cost − fuel × price`, so one sorted pass per station covers them
all.

### Fewer stops: `stop_cost`

The cheapest plan buys at every slightly cheaper station: New York to
Los Angeles takes 20 stops, some of them top-ups of under 2 gallons that save a cent a
gallon. A driver would rather stop less, so the API takes an optional
`stop_cost` and the same optimiser minimises **fuel cost + `stop_cost` ×
stops**.

| New York → Los Angeles | Fuel cost | Stops |
|---|---|---|
| `stop_cost=0` (default, cheapest fuel) | $847.13 | 20 |
| `stop_cost=10` | $854.90 | 7 |
| `stop_cost=25` | $874.30 | 6 |

Six is the fewest stops possible for 2,794 miles on a 500-mile tank, for 3%
more than the cheapest plan.

### Speed

For a cached cross-country route, planning takes about 150 ms. About 120 ms of
that is decoding the route, resampling it and finding the stations along it;
the optimiser takes the rest. A route not seen before adds the OSRM call, which
took 0.9–1.7 s in testing.

## Design decisions

- **Offline geocoding.** The brief asks for as few API calls as possible. With
  a local places table, OSRM is the only external call, and loading 6,600
  stations needs no network at all.
- **OSRM over Google, Mapbox or ORS.** No key, no signup, and one call returns
  everything the plan and the map need.
- **An exact optimiser, not a greedy rule.** "Go to the next cheaper station" is
  optimal only when stops are free. The dynamic program gives the same answer
  in that case, and stays exact when `stop_cost` makes stops cost something.
- **Stations in memory.** The station table is small and read-only at runtime.
  A grid in memory answers corridor queries in milliseconds; PostGIS would add
  a dependency for no gain at this size.
- **Flat-earth distances inside the corridor.** Over 10 miles the error against
  haversine is negligible, and it keeps the corridor search fast.
- **Both GeoJSON and an HTML map.** A client gets data it can draw however it
  likes; a reviewer gets a link to click.
- **One response shape for every plan.** Each response carries an
  `assumptions` list, so a caller can see what the numbers rest on.

## Assumptions

**Inputs**

- Locations are `"City, ST"`, `"City, State"` or `"lat,lon"`. Street
  addresses and ZIP codes aren't supported; use `lat,lon`.
- An ambiguous city name resolves to the most populous place with that name in
  the state. A city without a state is rejected rather than guessed.
- "Within the USA" means the contiguous states plus Alaska. Hawaii is rejected,
  since it can't be reached by road, and so is anything in Canada.

**Fuel data**

- The 620 Canadian rows in the file are dropped.
- Where the file lists a station twice, the lower price is kept.
- **Stations are placed at the centre of their town**, since the file has no
  coordinates. This is the biggest accuracy assumption, and the reason the
  corridor is 10 miles wide.
- 7 small towns in the file aren't in GeoNames under their listed name; their
  10 stations are skipped, and `load_stations` lists them.
- Prices are one fixed snapshot.

**Route and vehicle**

- OSRM's road distance is the source of truth; station miles along the route
  are scaled to match it, accurate to about a mile.
- The detour from the highway to a station isn't added to the distance or the
  fuel.
- The tank holds 50 gallons (500 miles at 10 mpg), fuel can be bought in any
  amount, and no reserve is kept.
- The vehicle starts empty and fills up near the start. If no station is within
  25 miles, it starts full, that fuel is left out of the total, and the
  response says so.
- Stations in the same town count as one stop, at the cheapest price.

## Tests

```bash
python manage.py test fuelroute
```

23 tests, no network:

- **Optimiser.** With `stop_cost=0` it must match the textbook greedy optimum
  on 1,500 random routes; with a stop cost it must match a brute force over
  every subset of stops on small routes. Every plan is replayed to check that
  the tank never runs dry or overfills.
- **Places.** City and state forms, abbreviations, "Saint"/"St." spellings,
  coordinates, and rejection of places outside the USA.
- **API.** The router is mocked. The tests check the stops chosen, that cost and
  gallons add up, that OSRM is called once per trip across GET, a repeat and
  POST, the 400 and 422 responses, the map page and the home page.

## Project structure

```
config/                      settings and root URLs
fuelroute/
  models.py                  FuelStation
  views.py                   /api/route/, /api/route/map/ and the home page
  serializers.py             input validation and the response shape
  services/
    places.py                offline geocoding (city/state, lat/lon)
    routing.py               OSRM client with caching
    stations.py              in-memory station grid, corridor search
    optimizer.py             fuel stop optimisation
    planner.py               ties route, stations and optimiser together
    geo.py                   haversine, polyline decoding, resampling
  management/commands/load_stations.py
  templates/fuelroute/       map and home pages
  tests/
data/                        fuel prices and the places table
scripts/build_places.py      rebuilds the places table from GeoNames
fuel-route.postman_collection.json
```

## What I'd do next

- Real station coordinates, from the exit numbers or a one-time batch
  geocode, so the corridor could narrow and detours could be counted.
- Truck routing (heights, weights, hazmat). OSRM's public profile is for cars.
- A self-hosted OSRM or a paid router; the public server is a demo with a
  fair-use policy.
- A fuel reserve and a configurable starting fuel level.
- Docker, a production server and live prices.

## AI usage

I built this with Claude Code (Anthropic) as a pair programmer. It helped
research the gas-station problem and the paper the optimiser rests on, build
the places table, write the optimiser's test oracles, profile the slow parts,
and draft this README. I reviewed all of the code myself.
