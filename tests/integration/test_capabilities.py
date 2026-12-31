from fastapi.testclient import TestClient


def test_capabilities_requires_authentication(client: TestClient) -> None:
    response = client.get("/api/capabilities")
    assert response.status_code == 401


def test_capabilities_returns_safe_registry_and_builtin_agents(
    logged_in,
) -> None:
    client = logged_in("capabilities@example.test")
    response = client.get("/api/capabilities")
    assert response.status_code == 200
    data = response.json()

    assert data["identity"]["name"] == "NEXARO Personal AI"
    assert data["summary"] == {
        "available": 4,
        "conditional": 1,
        "unavailable": 5,
    }
    assert {agent["id"] for agent in data["agents"]} == {
        "general",
        "developer",
        "security",
        "research",
        "writer",
        "productivity",
        "data",
        "devops",
        "architect",
        "tutor",
        "milo",
    }
    serialized = response.text.lower()
    for forbidden in ("qwen", "ollama", "sqlite", "password", "secret", "token"):
        assert forbidden not in serialized
