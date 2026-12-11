from urllib.parse import urlencode

from django.conf import settings
from django.shortcuts import render
from django.urls import reverse
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import TripRequestSerializer, plan_data
from .services import routing
from .services.optimizer import InfeasibleRoute
from .services.planner import plan_trip


def _plan(request, params):
    """Validate params and plan the trip. Returns (data, None) or (None, error response)."""
    serializer = TripRequestSerializer(data=params)
    if not serializer.is_valid():
        return None, Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    start, finish = serializer.validated_data["start"], serializer.validated_data["finish"]
    stop_cost = serializer.validated_data.get("stop_cost", settings.STOP_COST_DOLLARS)
    try:
        plan = plan_trip(start, finish, stop_cost)
    except (routing.NoRouteError, InfeasibleRoute) as e:
        return None, Response({"detail": str(e)}, status=status.HTTP_422_UNPROCESSABLE_ENTITY)
    except routing.RoutingError as e:
        return None, Response({"detail": str(e)}, status=status.HTTP_502_BAD_GATEWAY)

    query = urlencode({"start": start.query, "finish": finish.query, "stop_cost": f"{stop_cost:g}"})
    map_url = request.build_absolute_uri(f"{reverse('route-map')}?{query}")
    return plan_data(plan, stop_cost, map_url), None


class RouteView(APIView):
    """Plan the cheapest fuel stops between two US locations.

    GET /api/route/?start=New York, NY&finish=Los Angeles, CA[&stop_cost=0]
    or POST {"start": ..., "finish": ..., "stop_cost": 0}
    """

    def get(self, request):
        data, error = _plan(request, request.query_params)
        return error or Response(data)

    def post(self, request):
        data, error = _plan(request, request.data)
        return error or Response(data)


class RouteMapView(APIView):
    """The same plan drawn on an interactive map."""

    def get(self, request):
        data, error = _plan(request, request.query_params)
        if error:
            return error
        return render(request, "fuelroute/map.html", {"plan": data})


def home(request):
    """A form for trying the API in a browser."""
    return render(request, "fuelroute/home.html", {
        "stop_cost": f"{settings.STOP_COST_DOLLARS:g}",
        "api_url": reverse("route"),
        "map_url": reverse("route-map"),
    })
