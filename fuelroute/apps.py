from django.apps import AppConfig


class FuelrouteConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "fuelroute"

    def ready(self):
        # Load the places table (~0.25 s) at startup rather than on the first
        # request. The station index needs the database, so it loads lazily.
        from .services.places import _places

        _places()
