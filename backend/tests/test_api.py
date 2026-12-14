from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app


def test_health_check():
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_session_pantry_round_trip_and_isolation():
    with TestClient(app) as client:
        start = client.post("/sessions")
        assert start.status_code == 201
        owner = start.json()
        headers = {"X-Session-ID": owner["session_id"]}
        again = client.post("/sessions", headers=headers).json()
        assert again["user_id"] == owner["user_id"]
        assert again["session_id"] != owner["session_id"]
        assert client.get("/sessions/current", headers=headers).json() == owner
        other = {"X-Session-ID": client.post("/sessions").json()["session_id"]}
        assert client.get("/pantry").status_code == 422
        assert client.post("/sessions", headers={"X-Session-ID": str(uuid4())}).status_code == 404

        item = {"name": "Milk", "quantity": 1.5, "unit": "L"}
        created = client.post("/pantry", headers=headers, json=item)
        assert created.status_code == 201, created.text
        url = f"/pantry/{created.json()['id']}"
        assert client.get("/pantry", headers=other).json() == []
        assert client.delete(url, headers=other).status_code == 404
        assert client.patch(url, headers=other, json={"name": "Other"}).status_code == 404
        for invalid in [{}, {"days_until_expiry": 2}, {"unit": None}, {"quantity": -1}]:
            assert client.patch(url, headers=headers, json=invalid).status_code == 422
        edited = client.patch(url, headers=headers, json={"expiry_date": "2030-04-01"})
        assert edited.json()["expiry_date"] == "2030-04-01"
        assert edited.json()["quantity"] == 1.5
        assert client.get("/pantry", headers={"X-Session-ID": again["session_id"]}).json() == [
            edited.json()
        ]
        assert (
            client.patch(url, headers=headers, json={"expiry_date": None}).json()["expiry_date"]
            is None
        )
        assert client.delete(url, headers=headers).status_code == 204
        assert client.get("/pantry", headers=headers).json() == []
