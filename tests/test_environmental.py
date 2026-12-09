from app.models import EnvironmentalStat
from tests.conftest import create_ride, create_user, login_as


def test_environmental_calculations_completed_only_no_double_count(client, app):
    with app.app_context():
        driver = create_user("driver@example.com", "Driver")
        pax1 = create_user("pax1@example.com", "Pax 1")
        pax2 = create_user("pax2@example.com", "Pax 2")
        # 150 km route -> with 15.0 km/L => 10.0 L fuel saved -> 10.0 * 2.31 = 23.1 kg CO2 per passenger
        ride = create_ride(driver, total_seats=3, distance_km=150.0)
        cancelled_ride = create_ride(driver, total_seats=2, distance_km=100.0)
        ride_id = ride.id
        cancelled_ride_id = cancelled_ride.id
        driver_id = driver.id
        pax1_id = pax1.id
        pax2_id = pax2.id

    # Book both passengers on ride 1, and pax1 on ride 2 (which will be cancelled)
    login_as(client, "pax1@example.com")
    client.post(f"/rides/{ride_id}/book", data={"seats_booked": 1, "payment_method": "cash"})
    client.post(f"/rides/{cancelled_ride_id}/book", data={"seats_booked": 1, "payment_method": "cash"})

    login_as(client, "pax2@example.com")
    client.post(f"/rides/{ride_id}/book", data={"seats_booked": 1, "payment_method": "cash"})

    # Scheduled rides must NOT generate environmental stats
    with app.app_context():
        assert EnvironmentalStat.query.count() == 0

    # Cancel ride 2 & complete ride 1
    login_as(client, "driver@example.com", mode="driver")
    client.post(f"/rides/{cancelled_ride_id}/cancel", data={"reason": "No go"})
    client.post(f"/rides/{ride_id}/start")
    res = client.post(f"/rides/{ride_id}/complete", follow_redirects=True)
    assert res.status_code == 200

    # Repeated completion call must not double-count
    client.post(f"/rides/{ride_id}/complete", follow_redirects=True)

    with app.app_context():
        assert EnvironmentalStat.query.count() == 3  # pax1, pax2, driver
        p1_stat = EnvironmentalStat.query.filter_by(user_id=pax1_id, ride_id=ride_id).first()
        p2_stat = EnvironmentalStat.query.filter_by(user_id=pax2_id, ride_id=ride_id).first()
        d_stat = EnvironmentalStat.query.filter_by(user_id=driver_id, ride_id=ride_id).first()

        # Passenger avoided 1 vehicle (150 km) -> 10 L -> 23.1 kg CO2
        assert p1_stat.avoided_vehicle_km == 150.0
        assert p1_stat.estimated_fuel_saved_l == 10.0
        assert p1_stat.estimated_co2_reduced_kg == 23.1
        assert p2_stat.estimated_co2_reduced_kg == 23.1

        # Driver facilitated 2 passengers (300 avoided vehicle-km); driver's own vehicle NOT counted as avoided
        assert d_stat.participation_role == "driver"
        assert d_stat.avoided_vehicle_km == 300.0
        assert d_stat.estimated_fuel_saved_l == 20.0
        assert d_stat.estimated_co2_reduced_kg == 46.2

    # Verify dashboard page and JSON API for passenger
    login_as(client, "pax1@example.com")
    dash = client.get("/environmental-dashboard")
    assert dash.status_code == 200
    assert b"23.10" in dash.data

    api_res = client.get("/api/environmental-stats")
    assert api_res.status_code == 200
    payload = api_res.get_json()
    assert payload["totals"]["completed_rides"] == 1
    assert payload["totals"]["estimated_fuel_saved_l"] == 10.0
    assert payload["totals"]["estimated_co2_reduced_kg"] == 23.1
    assert payload["assumptions"]["fuel_emission_factor_kg_per_l"] == 2.31
