from fastapi.testclient import TestClient
from app.main import app

def test_home_and_openapi_smoke():
    with TestClient(app) as client:
        response = client.get("/")
        assert response.status_code == 200
        assert "Voter List Analyzer" in response.text
        assert client.get("/openapi.json").status_code == 200
