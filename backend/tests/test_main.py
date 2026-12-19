
import pytest
from fastapi.testclient import TestClient
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from main import app, events

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_events():
    events.clear()
    yield
    events.clear()


def make_event(
    event_id,
    event_type,
    timestamp,
    charger_id="CHG-001",
    session_id=None,
    meter_wh=None,
):
    event = {
        "event_id": event_id,
        "type": event_type,
        "charger_id": charger_id,
        "timestamp": timestamp,
    }

    if session_id is not None:
        event["session_id"] = session_id

    if meter_wh is not None:
        event["meter_wh"] = meter_wh

    return event


def test_heartbeat_event_is_accepted():
    event = make_event(
        "EV-1", "heartbeat", "2026-11-02T08:00:00Z"
    )

    response = client.post("/events", json=event)

    assert response.status_code == 200
    assert "EV-1" in events


def test_duplicate_event_is_ignored():
    event = make_event(
        "EV-1", "heartbeat", "2026-11-02T08:00:00Z"
    )

    client.post("/events", json=event)
    response = client.post("/events", json=event)

    assert response.status_code == 200
    assert len(events) == 1
    assert "Duplicate" in response.json()["message"]


def test_malformed_event_is_rejected():
    event = {
        "event_id": "EV-2",
        "type": "heartbeat",
        "charger_id": "CHG-001",
    }

    response = client.post("/events", json=event)

    assert response.status_code == 400
    assert len(events) == 0


def test_session_start_requires_meter_reading():
    event = make_event(
        "EV-3",
        "session_start",
        "2026-11-02T08:00:00Z",
        session_id="SES-001",
    )

    response = client.post("/events", json=event)

    assert response.status_code == 400


def test_unknown_event_type_is_ignored():
    event = make_event(
        "EV-4",
        "unknown_event",
        "2026-11-02T08:00:00Z",
    )

    response = client.post("/events", json=event)

    assert response.status_code == 200
    assert len(events) == 0


def test_session_event_onboards_charger():
    event = make_event(
        "EV-5",
        "session_start",
        "2026-11-02T08:00:00Z",
        session_id="SES-002",
        meter_wh=1000,
    )

    client.post("/events", json=event)

    response = client.get(
        "/chargers/offline?at=2026-11-02T08:01:00Z"
    )

    assert response.status_code == 200
    assert response.json()["offline"] == ["CHG-001"]


def test_charger_online_at_300_seconds():
    event = make_event(
        "EV-6", "heartbeat", "2026-11-02T08:00:00Z"
    )

    client.post("/events", json=event)

    response = client.get(
        "/chargers/offline?at=2026-11-02T08:05:00Z"
    )

    assert response.json()["offline"] == []


def test_charger_offline_after_300_seconds():
    event = make_event(
        "EV-7", "heartbeat", "2026-11-02T08:00:00Z"
    )

    client.post("/events", json=event)

    response = client.get(
        "/chargers/offline?at=2026-11-02T08:05:01Z"
    )

    assert response.json()["offline"] == ["CHG-001"]


def test_timezone_conversion():
    event = make_event(
        "EV-8",
        "heartbeat",
        "2026-11-02T13:30:00+05:30",
    )

    client.post("/events", json=event)

    response = client.get(
    "/chargers/offline?at=2026-11-02T08:04:00Z"
    )

    assert response.json()["offline"] == []



def test_out_of_order_session_events():
    meter = make_event(
        "EV-10",
        "meter_value",
        "2026-11-02T08:10:00Z",
        session_id="SES-003",
        meter_wh=5000,
    )

    start = make_event(
        "EV-9",
        "session_start",
        "2026-11-02T08:00:00Z",
        session_id="SES-003",
        meter_wh=2000,
    )

    meter_response = client.post("/events", json=meter)
    start_response = client.post("/events", json=start)

    print("Meter:", meter_response.status_code, meter_response.json())
    print("Start:", start_response.status_code, start_response.json())
    print("Stored events:", events)

    response = client.get("/sessions/SES-003/energy")

    print("Energy:", response.status_code, response.text)

    assert response.status_code == 200
    assert response.json()["energy_wh"] == 3000
    assert response.json()["status"] == "in_progress"


def test_missing_session_start_returns_409():
    event = make_event(
        "EV-11",
        "meter_value",
        "2026-11-02T08:10:00Z",
        session_id="SES-004",
        meter_wh=5000,
    )

    client.post("/events", json=event)

    response = client.get("/sessions/SES-004/energy")

    assert response.status_code == 409
    assert response.json() == {"error": "missing_start"}


def test_unknown_session_returns_404():
    response = client.get("/sessions/UNKNOWN/energy")

    assert response.status_code == 404


def test_invalid_offline_timestamp_returns_400():
    response = client.get(
        "/chargers/offline?at=invalid-date"
    )

    assert response.status_code == 400
