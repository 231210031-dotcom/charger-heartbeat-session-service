
from datetime import datetime, timezone
from typing import Any
from fastapi.responses import JSONResponse
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware


app = FastAPI(title="Charger Heartbeat and Session Service")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# In-memory storage. Events are kept by event_id to prevent duplicates.
events: dict[str, dict[str, Any]] = {}

VALID_TYPES = {
    "heartbeat",
    "session_start",
    "meter_value",
    "session_stop",
}


def parse_timestamp(value: str) -> datetime:
    """Convert an ISO-8601 timestamp into a timezone-aware UTC datetime."""
    if not isinstance(value, str):
        raise ValueError("timestamp must be a string")

    normalized = value.replace("Z", "+00:00")
    result = datetime.fromisoformat(normalized)

    if result.tzinfo is None:
        raise ValueError("timestamp must include a UTC offset")

    return result.astimezone(timezone.utc)


def utc_string(value: datetime) -> str:
    """Return a UTC timestamp in ISO-8601 format."""
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def valid_event(event: dict) -> bool:
    """Check the required fields for the four supported event types."""
    event_type = event.get("type")

    if not isinstance(event_type, str):
        return False

    if event_type not in VALID_TYPES:
        return True

    common_fields = ["event_id", "charger_id", "timestamp"]

    for field in common_fields:
        if field not in event or event[field] is None:
            return False

    if not isinstance(event["event_id"], str) or not event["event_id"]:
        return False

    if not isinstance(event["charger_id"], str) or not event["charger_id"]:
        return False

    try:
        parse_timestamp(event["timestamp"])
    except (ValueError, TypeError):
        return False

    if event_type in {"session_start", "meter_value", "session_stop"}:
        if not isinstance(event.get("session_id"), str) or not event["session_id"]:
            return False

        meter_wh = event.get("meter_wh")
        if isinstance(meter_wh, bool) or not isinstance(meter_wh, int):
            return False

    return True


def get_sorted_events() -> list[dict]:
    """Return stored events ordered by their event timestamps."""
    return sorted(
        events.values(),
        key=lambda event: parse_timestamp(event["timestamp"])
    )


def get_chargers(at: datetime) -> list[dict]:
    """Build charger status information at a particular time."""
    charger_events: dict[str, list[dict]] = {}

    for event in events.values():
        event_time = parse_timestamp(event["timestamp"])

        if event_time <= at:
            charger_events.setdefault(event["charger_id"], []).append(event)

    result = []

    for charger_id, charger_items in charger_events.items():
        heartbeats = [
            item for item in charger_items
            if item["type"] == "heartbeat"
        ]

        first_seen = min(
            parse_timestamp(item["timestamp"]) for item in charger_items
        )

        last_heartbeat = (
            max(parse_timestamp(item["timestamp"]) for item in heartbeats)
            if heartbeats else None
        )

        is_offline = (
            last_heartbeat is None
            or (at - last_heartbeat).total_seconds() > 300
        )

        result.append({
            "charger_id": charger_id,
            "status": "offline" if is_offline else "online",
            "last_heartbeat": (
                utc_string(last_heartbeat) if last_heartbeat else None
            ),
            "first_seen": utc_string(first_seen),
        })

    return sorted(result, key=lambda item: item["charger_id"])


def get_session_data(session_id: str) -> dict | None:
    """Calculate a session's status and energy from its stored events."""
    session_events = [
        event for event in events.values()
        if event.get("session_id") == session_id
    ]

    if not session_events:
        return None

    session_events.sort(
        key=lambda event: parse_timestamp(event["timestamp"])
    )

    starts = [
        event for event in session_events
        if event["type"] == "session_start"
    ]

    meters = [
        event for event in session_events
        if event["type"] == "meter_value"
    ]

    stops = [
        event for event in session_events
        if event["type"] == "session_stop"
    ]

    charger_id = session_events[0]["charger_id"]

    if not starts:
        return {
            "session_id": session_id,
            "charger_id": charger_id,
            "status": "missing_start",
            "energy_wh": None,
        }

    start = starts[0]
    start_time = parse_timestamp(start["timestamp"])
    start_reading = start["meter_wh"]

    if stops:
        stop = stops[0]
        energy = stop["meter_wh"] - start_reading

        return {
            "session_id": session_id,
            "charger_id": start["charger_id"],
            "status": "completed",
            "energy_wh": energy,
        }

    valid_meters = [
        meter for meter in meters
        if parse_timestamp(meter["timestamp"]) >= start_time
    ]

    if valid_meters:
        latest_meter = max(
            valid_meters,
            key=lambda event: parse_timestamp(event["timestamp"])
        )
        energy = latest_meter["meter_wh"] - start_reading
    else:
        energy = 0

    return {
        "session_id": session_id,
        "charger_id": start["charger_id"],
        "status": "in_progress",
        "energy_wh": energy,
    }


@app.post("/events")
def ingest_event(event: dict):
    if not isinstance(event, dict) or not valid_event(event):
        raise HTTPException(
            status_code=400,
            detail="Malformed event"
        )

    # Unknown event types are accepted but ignored.
    if event["type"] not in VALID_TYPES:
        return {"status": "accepted", "message": "Event ignored"}

    event_id = event["event_id"]

    # A retry must not create a second event.
    if event_id in events:
        return {"status": "accepted", "message": "Duplicate event ignored"}

    events[event_id] = event.copy()

    return {"status": "accepted", "message": "Event stored"}


@app.get("/chargers/offline")
def offline_chargers(at: str = Query(...)):
    try:
        requested_time = parse_timestamp(at)
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Invalid timestamp")

    chargers = get_chargers(requested_time)

    offline = [
        charger["charger_id"]
        for charger in chargers
        if charger["status"] == "offline"
    ]

    return {
        "at": utc_string(requested_time),
        "offline": sorted(offline),
    }


@app.get("/sessions/{session_id}/energy")
def session_energy(session_id: str):
    result = get_session_data(session_id)

    if result is None:
        raise HTTPException(status_code=404, detail="Unknown session")

    if result["status"] == "missing_start":
      
     return JSONResponse(
        status_code=409,
        content={"error": "missing_start"}
    )

@app.get("/chargers")
def all_chargers(at: str | None = None):
    if at is None:
        if not events:
            return {"at": None, "chargers": []}

        requested_time = max(
            parse_timestamp(event["timestamp"])
            for event in events.values()
        )
    else:
        try:
            requested_time = parse_timestamp(at)
        except (ValueError, TypeError):
            raise HTTPException(status_code=400, detail="Invalid timestamp")

    return {
        "at": utc_string(requested_time),
        "chargers": get_chargers(requested_time),
    }


@app.get("/sessions")
def all_sessions():
    session_ids = sorted({
        event["session_id"]
        for event in events.values()
        if event["type"] in {
            "session_start", "meter_value", "session_stop"
        }
    })

    result = []

    for session_id in session_ids:
        session = get_session_data(session_id)

        result.append({
            "session_id": session_id,
            "charger_id": session["charger_id"],
            "status": session["status"],
            "energy_wh": session["energy_wh"],
        })

    return {"sessions": result}


if __name__ == "__main__":
    import os
    import uvicorn

    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run(app, host="0.0.0.0", port=port)
