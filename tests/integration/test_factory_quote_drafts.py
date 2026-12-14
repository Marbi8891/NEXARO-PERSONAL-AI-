"""Borradores de presupuesto por la API (modo QUOTE): no tocan el encargo hasta que una persona
los aplica, los importes salen del encargo, no se pisan cambios y son inmutables."""

import sqlite3
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexaro_core.database import Database
from tests.conftest import HEADERS, audit_actions

Factory = Callable[..., TestClient]
BASE = "/api/factory/engagements"

DRAFT = {
    "requirements": [
        {"kind": "funcional", "text": "Reservar cita", "origin": "ia"},
        {"kind": "pregunta", "text": "¿Pagos online?", "origin": "ia"},
    ],
    "work_items": [
        {"phase": "Desarrollo", "description": "Reservas", "hours": 10, "covers": [0]},
        {"phase": "Pruebas", "description": "Pruebas", "hours": 2.5, "covers": [0]},
        {"phase": "Despliegue", "description": "Publicar", "hours": 1.5},
    ],
}


def engagement(client: TestClient, **body: Any) -> dict[str, Any]:
    data = {"client_name": "Peluquería Ana", "title": "Web", "hourly_rate_cents": 5000, **body}
    response = client.post(BASE, json=data, headers=HEADERS)
    assert response.status_code == 201, response.text
    return dict(response.json())


def drafts(client: TestClient, engagement_id: str) -> str:
    return f"{BASE}/{engagement_id}/quote-drafts"


def new_draft(client: TestClient, engagement_id: str, body: dict | None = None) -> dict[str, Any]:
    response = client.post(drafts(client, engagement_id), json=body or DRAFT, headers=HEADERS)
    assert response.status_code == 201, response.text
    return dict(response.json())


def test_draft_does_not_touch_the_engagement_until_applied(
    logged_in: Factory, database: Database
) -> None:
    ana = logged_in("ana@example.com")
    e = engagement(ana)
    draft = new_draft(ana, e["id"])
    assert (draft["version"], draft["source"], draft["status"]) == (1, "user", "draft")
    assert draft["stale"] is False and draft["hours"] == 14
    # 14 h a 50 €/h = 700 €; +10 % = 770; IVA 21 % = 161,70; total 931,70.
    assert draft["budget"]["total_cents"] == 93170
    assert {c["code"] for c in draft["checks"]} == {"open_questions", "history_insufficient"}
    assert draft["warnings"] == 1
    assert ana.get(f"{BASE}/{e['id']}").json()["work_items"] == []

    applied = ana.post(f"{drafts(ana, e['id'])}/{draft['id']}/apply", headers=HEADERS)
    assert applied.status_code == 200, applied.text
    body = applied.json()
    assert [w["hours"] for w in body["work_items"]] == [10, 2.5, 1.5]
    assert "covers" not in body["work_items"][0]
    assert [r["text"] for r in body["requirements"]] == ["Reservar cita", "¿Pagos online?"]
    assert body["budget"]["total_cents"] == 93170
    listed = ana.get(drafts(ana, e["id"])).json()["drafts"]
    assert [(d["version"], d["status"]) for d in listed] == [(1, "applied")]
    actions = audit_actions(database)
    assert {"factory.quote_draft.create", "factory.quote_draft.apply"} <= set(actions)


def test_money_follows_the_engagement_rate(logged_in: Factory) -> None:
    ana = logged_in("ana@example.com")
    e = engagement(ana)
    draft = new_draft(ana, e["id"])
    ana.patch(f"{BASE}/{e['id']}", json={"hourly_rate_cents": 10000}, headers=HEADERS)
    again = ana.get(f"{drafts(ana, e['id'])}/{draft['id']}").json()
    assert again["budget"]["subtotal_cents"] == 140000
    assert again["stale"] is False  # la tarifa no forma parte del contenido del borrador


def test_a_changed_engagement_is_not_overwritten(logged_in: Factory) -> None:
    ana = logged_in("ana@example.com")
    e = engagement(ana)
    draft = new_draft(ana, e["id"])
    ana.put(
        f"{BASE}/{e['id']}/work-items",
        json={"items": [{"phase": "Desarrollo", "description": "a mano", "hours": 3}]},
        headers=HEADERS,
    )
    assert ana.get(f"{drafts(ana, e['id'])}/{draft['id']}").json()["stale"] is True
    response = ana.post(f"{drafts(ana, e['id'])}/{draft['id']}/apply", headers=HEADERS)
    assert response.status_code == 409
    assert "ha cambiado" in response.json()["detail"]
    assert ana.get(f"{BASE}/{e['id']}").json()["work_items"][0]["description"] == "a mano"


def test_decisions_happen_once(logged_in: Factory) -> None:
    ana = logged_in("ana@example.com")
    e = engagement(ana)
    first = new_draft(ana, e["id"])
    second = new_draft(ana, e["id"])
    assert second["version"] == 2
    url = drafts(ana, e["id"])
    assert ana.post(f"{url}/{first['id']}/discard", headers=HEADERS).status_code == 204
    assert ana.post(f"{url}/{first['id']}/apply", headers=HEADERS).status_code == 409
    assert ana.post(f"{url}/{first['id']}/discard", headers=HEADERS).status_code == 409
    assert ana.post(f"{url}/{second['id']}/apply", headers=HEADERS).status_code == 200
    assert ana.post(f"{url}/{second['id']}/apply", headers=HEADERS).status_code == 409


def test_history_comes_from_previous_quoted_engagements(logged_in: Factory) -> None:
    ana = logged_in("ana@example.com")
    for hours in (2, 3, 3):
        old = engagement(ana)
        ana.put(
            f"{BASE}/{old['id']}/work-items",
            json={"items": [{"phase": "Desarrollo", "description": "x", "hours": hours}]},
            headers=HEADERS,
        )
        ana.patch(f"{BASE}/{old['id']}", json={"status": "entregado"}, headers=HEADERS)
    # Un encargo en «brief» no cuenta como referencia.
    engagement(ana)
    draft = new_draft(ana, engagement(ana)["id"])  # 14 h frente a una mediana de 3 h
    outlier = next(c for c in draft["checks"] if c["code"] == "history_outlier")
    assert outlier["message"] == "14 h frente a una mediana de 3 h en 3 encargos anteriores"


def test_validation_and_origin(logged_in: Factory) -> None:
    ana = logged_in("ana@example.com")
    e = engagement(ana)
    url = drafts(ana, e["id"])
    bad = {**DRAFT, "work_items": [{"phase": "D", "description": "x", "hours": 1, "covers": [5]}]}
    response = ana.post(url, json=bad, headers=HEADERS)
    assert response.status_code == 422 and "no existe" in response.json()["detail"]
    assert ana.post(url, json={**DRAFT, "work_items": []}, headers=HEADERS).status_code == 422
    assert ana.post(url, json=DRAFT).status_code == 403  # sin Origin


def test_foreign_drafts_are_404(logged_in: Factory) -> None:
    ana = logged_in("ana@example.com")
    bea = logged_in("bea@example.com")
    e = engagement(ana)
    draft = new_draft(ana, e["id"])
    url = f"{drafts(ana, e['id'])}/{draft['id']}"
    for method, path in [
        ("GET", drafts(ana, e["id"])),
        ("POST", drafts(ana, e["id"])),
        ("GET", url),
        ("POST", f"{url}/apply"),
        ("POST", f"{url}/discard"),
    ]:
        response = bea.request(method, path, json=DRAFT, headers=HEADERS)
        assert response.status_code == 404, (method, path, response.status_code)
    # Un borrador de otro encargo propio tampoco se encuentra por este encargo.
    other = engagement(ana)
    assert ana.get(f"{drafts(ana, other['id'])}/{draft['id']}").status_code == 404
    assert ana.get(url).json()["status"] == "draft"


def test_drafts_are_immutable_in_the_database(logged_in: Factory, database: Database) -> None:
    ana = logged_in("ana@example.com")
    draft = new_draft(ana, engagement(ana)["id"])
    with database.connect() as db:
        for statement in (
            "UPDATE factory_quote_drafts SET work_items_json = '[]' WHERE id = ?",
            "UPDATE factory_quote_drafts SET checks_json = '[]' WHERE id = ?",
            "UPDATE factory_quote_drafts SET status = 'draft' WHERE id = ?",
        ):
            with pytest.raises(sqlite3.IntegrityError, match="no se modifica"):
                db.execute(statement, (draft["id"],))
        db.execute(
            "UPDATE factory_quote_drafts SET status = 'discarded',"
            " decided_at = CURRENT_TIMESTAMP WHERE id = ?",
            (draft["id"],),
        )
        with pytest.raises(sqlite3.IntegrityError, match="no se modifica"):
            db.execute(
                "UPDATE factory_quote_drafts SET status = 'applied' WHERE id = ?", (draft["id"],)
            )


def test_deleting_the_engagement_deletes_its_drafts(logged_in: Factory, database: Database) -> None:
    ana = logged_in("ana@example.com")
    e = engagement(ana)
    new_draft(ana, e["id"])
    assert ana.delete(f"{BASE}/{e['id']}", headers=HEADERS).status_code == 204
    with database.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM factory_quote_drafts").fetchone()[0] == 0
