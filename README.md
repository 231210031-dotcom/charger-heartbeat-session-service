# Charger Heartbeat and Session Service

A backend service built using Python and FastAPI to process EV charger events, monitor charger availability, and calculate charging session energy.

## Features

- Event ingestion through REST API.
- Duplicate event detection using event IDs.
- Validation of malformed events.
- Charger offline detection using heartbeat timestamps.
- Session energy calculation using meter readings.
- Timezone-aware timestamp processing.
- Automated tests using Pytest.

## Tech Stack

- Python
- FastAPI
- Uvicorn
- Pytest
- HTTPX

## Project Structure

```text
Massive_SDE_Assignment/
├── backend/
│   ├── main.py
│   ├── requirements.txt
│   ├── tests/
│   │   └── test_main.py
│   └── load_data.py
├── .gitignore
└── README.md
```

## Setup

Install dependencies:

```bash
python -m pip install -r backend/requirements.txt
```

Run the backend:

```bash
cd backend
python main.py
```

API documentation:

http://127.0.0.1:8000/docs

## Run Tests

From the backend directory:

```bash
python -m pytest -v
```

## API Endpoints

| Method | Endpoint                        | Purpose                  |
| ------ | ------------------------------- | ------------------------ |
| POST   | `/events`                       | Ingest charger events    |
| GET    | `/chargers/offline`             | Find offline chargers    |
| GET    | `/sessions/{session_id}/energy` | Calculate session energy |
| GET    | `/chargers`                     | List chargers            |
| GET    | `/sessions`                     | List sessions            |

## Storage

The current implementation uses in-memory storage. Event data is cleared when the server restarts.
