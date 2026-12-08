import json
from unittest.mock import patch

from tests.conftest import create_user, login_as


def test_reverse_geocoding_validates_coordinates_and_returns_nominatim_address(client):
    with client.application.app_context():
        create_user("map-user@example.com", "Map User", role="passenger")
    login_as(client, "map-user@example.com")

    invalid = client.get("/api/maps/reverse?lat=91&lng=77")
    assert invalid.status_code == 400

    with patch("app.routes.rides.urllib.request.urlopen") as response_mock:
        response = response_mock.return_value.__enter__.return_value
        response.read.return_value = json.dumps(
            {"display_name": "MG Road, Bengaluru, Karnataka, India"}
        ).encode("utf-8")
        result = client.get("/api/maps/reverse?lat=12.9756&lng=77.6066")

    assert result.status_code == 200
    assert result.get_json()["display_name"] == "MG Road, Bengaluru, Karnataka, India"


def test_offer_ride_contains_location_selection_controls(client, app):
    with app.app_context():
        create_user("maps-driver@example.com", "Maps Driver", role="driver")

    login_as(client, "maps-driver@example.com")
    response = client.get("/rides/create")

    assert response.status_code == 200
    assert b"select-pickup-map" in response.data
    assert b"select-destination-map" in response.data
    assert b'name="source_lat"' in response.data
    assert b'type="hidden" id="source_lat"' in response.data
    assert b"reset-map-view" not in response.data
    assert b"coordFallback" not in response.data


def test_passenger_search_has_coordinate_route_selection_and_preview(client, app):
    with app.app_context():
        create_user("maps-passenger@example.com", "Maps Passenger", role="passenger")

    login_as(client, "maps-passenger@example.com")
    response = client.get("/rides/search")

    assert response.status_code == 200
    assert b'id="search-map"' in response.data
    assert b'id="search-select-pickup-map"' in response.data
    assert b'id="search-select-destination-map"' in response.data
    assert b'name="source_lat"' in response.data
    assert b'name="dest_lat"' in response.data
    assert b'id="search-route-summary"' in response.data
    assert b'name="preferred_departure_time"' in response.data
    assert b"Select Pickup on Map" in response.data
    assert b"Select Drop-off on Map" in response.data
