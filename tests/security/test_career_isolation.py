"""Career Assistant (ADR-0037): lo de otro usuario no existe (404) en ninguna ruta, sus elementos
del perfil no sirven como evidencia y el esquema impide mezclar propietarios."""

import sqlite3
import uuid
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from nexaro_core.database import Database
from tests.conftest import HEADERS

Factory = Callable[..., TestClient]
API = "/api/career"


def test_foreign_application_is_404_everywhere(logged_in: Factory) -> None:
    ana = logged_in("ana@example.com")
    bea = logged_in("bea@example.com")
    app = ana.post(
        f"{API}/applications", json={"raw_text": "Oferta de Ana"}, headers=HEADERS
    ).json()
    path = f"{API}/applications/{app['id']}"
    calls = [
        ("GET", path, None),
        ("PATCH", path, {"notes": "robado"}),
        ("DELETE", path, None),
        ("PUT", f"{path}/requirements", {"items": []}),
        ("POST", f"{path}/extract", {}),
        ("POST", f"{path}/match/suggest", {"positions": [1]}),
        ("POST", f"{path}/match", {"verdicts": [], "requirements_revision": "x"}),
    ]
    for method, url, body in calls:
        response = bea.request(method, url, json=body, headers=HEADERS)
        assert response.status_code == 404, (method, url, response.status_code)
    assert bea.get(f"{API}/applications").json()["applications"] == []
    # La misma oferta en otra cuenta no choca con la de Ana ni revela que existe.
    same = bea.post(f"{API}/applications", json={"raw_text": "Oferta de Ana"}, headers=HEADERS)
    assert same.status_code == 201
    assert ana.get(path).json()["notes"] == ""


def test_foreign_profile_items(logged_in: Factory) -> None:
    ana = logged_in("ana@example.com")
    bea = logged_in("bea@example.com")
    item = ana.post(
        f"{API}/profile/items", json={"kind": "skill", "title": "Excel"}, headers=HEADERS
    ).json()
    url = f"{API}/profile/items/{item['id']}"
    assert bea.patch(url, json={"title": "x"}, headers=HEADERS).status_code == 404
    assert bea.delete(url, headers=HEADERS).status_code == 404
    related = {"kind": "skill", "title": "Word", "related_item_id": item["id"]}
    assert bea.post(f"{API}/profile/items", json=related, headers=HEADERS).status_code == 422
    assert bea.get(f"{API}/profile").json()["items"] == []
    assert bea.get(f"{API}/export").json()["items"] == []

    # Bea no puede citar un elemento de Ana como evidencia en su propio análisis.
    app = bea.post(
        f"{API}/applications", json={"raw_text": "Oferta de Bea"}, headers=HEADERS
    ).json()
    path = f"{API}/applications/{app['id']}"
    bea.put(
        f"{path}/requirements",
        json={"items": [{"importance": "obligatorio", "category": "herramienta", "text": "Excel"}]},
        headers=HEADERS,
    )
    forged = {
        "verdicts": [{"position": 1, "verdict": "cumple", "evidence": [item["id"]]}],
        "requirements_revision": bea.get(path).json()["offer"]["requirements_revision"],
    }
    assert bea.post(f"{path}/match", json=forged, headers=HEADERS).status_code == 422

    # Borrar todo lo de Bea no toca a Ana.
    assert bea.delete(f"{API}/profile", headers=HEADERS).status_code == 204
    assert len(ana.get(f"{API}/profile").json()["items"]) == 1


def test_schema_rejects_cross_owner_links(logged_in: Factory, database: Database) -> None:
    logged_in("ana@example.com")
    logged_in("bea@example.com")
    with database.connect() as db:
        ana, bea = (r["id"] for r in db.execute("SELECT id FROM users ORDER BY email"))
        offer = str(uuid.uuid4())
        db.execute(
            "INSERT INTO career_offers (id, owner_user_id, source, raw_text, sha256)"
            " VALUES (?, ?, 'paste', 't', ?)",
            (offer, ana, "0" * 64),
        )
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO career_applications (id, owner_user_id, offer_id) VALUES (?, ?, ?)",
                (str(uuid.uuid4()), bea, offer),
            )


def test_import_and_context_document_stay_with_their_owner(
    logged_in: Factory, database: Database
) -> None:
    ana = logged_in("ana@example.com")
    bea = logged_in("bea@example.com")
    data = {"format": "nexaro-career-profile", "items": [{"kind": "skill", "title": "Excel"}]}
    ana.post(f"{API}/profile/import", json=data, headers=HEADERS)
    assert bea.get(f"{API}/profile").json()["items"] == []
    doc = ana.post(f"{API}/profile/document", headers=HEADERS).json()
    assert bea.get(f"/api/writing/{doc['document_id']}").status_code == 404
    with database.connect() as db:
        bea_id = db.execute("SELECT id FROM users WHERE email = 'bea@example.com'").fetchone()[0]
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO career_profiles (owner_user_id, context_document_id) VALUES (?, ?)",
                (bea_id, doc["document_id"]),
            )
