from app.extensions import db
from app.models import Booking, Message
from tests.conftest import create_ride, create_user, login_as


def test_private_messaging_authorization_privacy_and_reporting(client, app):
    with app.app_context():
        driver = create_user("driver@example.com", "Driver Secret", phone_number="9876543210")
        pax = create_user("pax@example.com", "Pax Secret", phone_number="1234509876")
        intruder = create_user("intruder@example.com", "Intruder")
        ride = create_ride(driver, total_seats=2)
        ride_id = ride.id

    # Book ride as passenger
    login_as(client, "pax@example.com")
    client.post(f"/rides/{ride_id}/book", data={"seats_booked": 1, "payment_method": "cash"}, follow_redirects=True)
    with app.app_context():
        booking_id = Booking.query.filter_by(ride_id=ride_id).first().id

    # Passenger sends a message
    send_res = client.post(
        f"/api/chat/{booking_id}/messages",
        json={"content": "Hi, where is the exact pickup corner?"},
    )
    assert send_res.status_code == 201
    msg_data = send_res.get_json()["message"]
    assert msg_data["sender_role"] == "Passenger"
    assert "1234509876" not in str(msg_data)
    assert "9876543210" not in str(msg_data)

    # Intruder is blocked from HTML chat and JSON API
    login_as(client, "intruder@example.com")
    assert client.get(f"/chat/{booking_id}").status_code == 403
    assert client.get(f"/api/chat/{booking_id}/messages").status_code == 403
    assert (
        client.post(f"/api/chat/{booking_id}/messages", json={"content": "hello"}).status_code
        == 403
    )

    # Driver opens inbox and chat; phone numbers are never leaked
    login_as(client, "driver@example.com")
    inbox_res = client.get("/messages")
    assert inbox_res.status_code == 200
    assert b"Pax Secret" in inbox_res.data
    assert b"1234509876" not in inbox_res.data

    chat_res = client.get(f"/chat/{booking_id}")
    assert chat_res.status_code == 200
    assert b"Hi, where is the exact pickup corner?" in chat_res.data
    assert b"1234509876" not in chat_res.data
    assert b"9876543210" not in chat_res.data

    # Driver reports inappropriate message
    msg_id = msg_data["id"]
    report_res = client.post(
        f"/api/messages/{msg_id}/report",
        json={"reason": "Spam or solicitation"},
    )
    assert report_res.status_code == 200

    with app.app_context():
        msg = db.session.get(Message, msg_id)
        assert msg.is_reported is True
        assert msg.report_reason == "Spam or solicitation"
        assert msg.is_read is True
