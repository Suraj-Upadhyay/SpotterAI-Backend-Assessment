import csv
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from fuelroute.models import FuelStation
from fuelroute.services import stations
from fuelroute.services.places import STATES, find_city


class Command(BaseCommand):
    help = "Load the fuel price CSV into FuelStation, geocoded by city and state."

    def add_arguments(self, parser):
        parser.add_argument("csv", nargs="?", default=str(settings.FUEL_PRICES_FILE))

    def handle(self, *args, csv: str, **options):
        rows = self._read(csv)
        by_id: dict[int, FuelStation] = {}
        missed: set[tuple[str, str]] = set()
        skipped_non_us = 0

        for row in rows:
            state = row["State"].strip()
            if state not in STATES:
                skipped_non_us += 1
                continue
            city = row["City"].strip()
            coords = find_city(city, state)
            if not coords:
                missed.add((city, state))
                continue
            opis_id = int(row["OPIS Truckstop ID"])
            price = Decimal(row["Retail Price"])
            # The file lists some stops twice under different names; keep the
            # cheaper price, since that's what a driver would pay there.
            if opis_id in by_id and by_id[opis_id].price <= price:
                continue
            by_id[opis_id] = FuelStation(
                opis_id=opis_id,
                name=row["Truckstop Name"].strip(),
                address=row["Address"].strip(),
                city=city.title(),
                state=state,
                rack_id=int(row["Rack ID"]) if row["Rack ID"] else None,
                price=price,
                lat=coords[0],
                lon=coords[1],
            )

        with transaction.atomic():
            FuelStation.objects.all().delete()
            FuelStation.objects.bulk_create(by_id.values(), batch_size=1000)
        stations.clear_cache()

        self.stdout.write(self.style.SUCCESS(
            f"Loaded {len(by_id)} stations from {len(rows)} rows "
            f"({skipped_non_us} non-US rows skipped)."
        ))
        if missed:
            self.stdout.write(
                f"{len(missed)} cities not found, their stations skipped: "
                + "; ".join(f"{c}, {s}" for c, s in sorted(missed))
            )

    @staticmethod
    def _read(path: str) -> list[dict]:
        with open(path, newline="", encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))
