import hashlib
from collections.abc import Callable

from fastapi.testclient import TestClient

from nexaro_api.main import create_app
from nexaro_core.identity import create_user
from tests.conftest import HEADERS, PASSWORD, login
from tests.integration.test_chat_stream import StreamProvider, events_of

Factory = Callable[..., TestClient]
DESKTOP_HEADERS = {"X-NEXARO-Desktop": "1"}


def pair_device(web: TestClient, app: object, name: str = "NEXARO IDE") -> tuple[str, str]:
    electron = TestClient(app)
    started = electron.post(
        "/api/desktop/pairings",
        json={"device_name": name},
        headers=DESKTOP_HEADERS,
    )
    assert started.status_code == 201, started.text
    pairing = started.json()
    approved = web.post(
        "/api/desktop/pairings/approve",
        json={"approval_token": pairing["approval_token"]},
        headers=HEADERS,
    )
    assert approved.status_code == 200, approved.text
    consumed = electron.post(
        "/api/desktop/pairings/consume",
        json={"pairing_id": pairing["pairing_id"], "verifier": pairing["verifier"]},
        headers=DESKTOP_HEADERS,
    )
    assert consumed.status_code == 200, consumed.text
    result = consumed.json()
    assert result["status"] == "authorized"
    return result["device_token"], result["device_id"]


def test_device_can_chat_and_read_its_own_conversations_without_origin(
    logged_in: Factory, app: object
) -> None:
    web = logged_in("desktop-chat@example.com")
    token, device_id = pair_device(web, app)
    electron = TestClient(app)
    auth = {"Authorization": f"Bearer {token}"}

    response = electron.post(
        "/api/chat",
        json={"message": "Explícame una función de Python", "agent": "tutor"},
        headers=auth,
    )
    assert response.status_code == 200, response.text
    conversation_id = response.json()["conversation_id"]

    listed = electron.get("/api/conversations", headers=auth)
    assert listed.status_code == 200
    assert any(item["id"] == conversation_id for item in listed.json()["conversations"])

    detail = electron.get(f"/api/conversations/{conversation_id}", headers=auth)
    assert detail.status_code == 200
    assert [item["role"] for item in detail.json()["messages"]] == ["user", "assistant"]

    revoked = web.delete(f"/api/desktop/devices/{device_id}", headers=HEADERS)
    assert revoked.status_code == 204
    assert electron.get("/api/conversations", headers=auth).status_code == 401


def test_device_token_can_use_streaming_without_origin(settings, database) -> None:
    app = create_app(settings, chat_provider=StreamProvider())
    email = "desktop-stream@example.com"
    with TestClient(app) as web:
        with database.connect() as db:
            create_user(db, email, PASSWORD, approved=True)
        assert login(web, email).status_code == 200
        token, _ = pair_device(web, app)
        electron = TestClient(app)
        response = electron.post(
            "/api/chat/stream",
            json={"message": "hola", "agent": "tutor"},
            headers={"Authorization": f"Bearer {token}"},
        )

    assert response.status_code == 200, response.text
    events = events_of(response)
    assert events[0]["event"] == "start"
    assert [event["event"] for event in events][-1] == "done"
    answer = "".join(event["content"] for event in events if event["event"] == "token")
    assert answer == "Hola, mundo"


def test_device_scope_is_checked_for_each_chat_capability(
    logged_in: Factory, app: object, database
) -> None:
    web = logged_in("desktop-scope@example.com")
    token, device_id = pair_device(web, app)
    with database.connect() as db:
        db.execute(
            "UPDATE desktop_devices SET scopes = 'conversations:read' WHERE id = ?",
            (device_id,),
        )

    electron = TestClient(app)
    auth = {"Authorization": f"Bearer {token}"}
    denied = electron.post(
        "/api/chat",
        json={"message": "hola", "agent": "tutor"},
        headers=auth,
    )
    assert denied.status_code == 403
    assert electron.get("/api/conversations", headers=auth).status_code == 200


def test_device_cannot_read_conversations_without_read_scope(
    logged_in: Factory, app: object, database
) -> None:
    web = logged_in("desktop-read-scope@example.com")
    token, device_id = pair_device(web, app)
    with database.connect() as db:
        db.execute(
            "UPDATE desktop_devices SET scopes = 'chat:write' WHERE id = ?",
            (device_id,),
        )

    electron = TestClient(app)
    auth = {"Authorization": f"Bearer {token}"}
    created = electron.post(
        "/api/chat",
        json={"message": "hola", "agent": "tutor"},
        headers=auth,
    )
    assert created.status_code == 200
    assert electron.get("/api/conversations", headers=auth).status_code == 403


def test_device_cannot_use_custom_agents_projects_documents_or_attachments(
    logged_in: Factory, app: object
) -> None:
    web = logged_in("desktop-restrictions@example.com")
    token, _ = pair_device(web, app)
    electron = TestClient(app)
    auth = {"Authorization": f"Bearer {token}"}
    bodies = [
        {"message": "hola", "agent": "custom-agent"},
        {"message": "hola", "agent": "tutor", "project_id": "project-1"},
        {"message": "hola", "agent": "tutor", "document_organization_id": "org-1"},
        {"message": "hola", "agent": "tutor", "file_ids": ["file-1"]},
    ]
    for body in bodies:
        response = electron.post("/api/chat", json=body, headers=auth)
        assert response.status_code == 403, (body, response.text)


def test_device_cannot_read_another_users_conversation(logged_in: Factory, app: object) -> None:
    alice = logged_in("desktop-isolation-alice@example.com")
    bob = logged_in("desktop-isolation-bob@example.com")
    token, _ = pair_device(alice, app)
    created = bob.post(
        "/api/chat",
        json={"message": "contenido privado de Bob"},
        headers=HEADERS,
    )
    assert created.status_code == 200
    conversation_id = created.json()["conversation_id"]

    electron = TestClient(app)
    auth = {"Authorization": f"Bearer {token}"}
    response = electron.get(f"/api/conversations/{conversation_id}", headers=auth)
    assert response.status_code == 404
    continued = electron.post(
        "/api/chat",
        json={
            "message": "intento acceder a la conversación ajena",
            "agent": "tutor",
            "conversation_id": conversation_id,
        },
        headers=auth,
    )
    assert continued.status_code == 404


def test_browser_session_chat_still_requires_origin(
    logged_in: Factory,
) -> None:
    web = logged_in("desktop-csrf@example.com")
    response = web.post("/api/chat", json={"message": "hola"})
    assert response.status_code == 403


def test_device_cannot_rename_or_delete_conversations(logged_in: Factory, app: object) -> None:
    web = logged_in("desktop-mutations@example.com")
    token, _ = pair_device(web, app)
    electron = TestClient(app)
    auth = {"Authorization": f"Bearer {token}"}
    created = electron.post(
        "/api/chat",
        json={"message": "hola", "agent": "tutor"},
        headers=auth,
    )
    assert created.status_code == 200
    conversation_id = created.json()["conversation_id"]

    browser_headers = {**auth, **HEADERS}
    renamed = electron.patch(
        f"/api/conversations/{conversation_id}",
        json={"title": "nuevo título"},
        headers=browser_headers,
    )
    assert renamed.status_code == 401
    deleted = electron.delete(f"/api/conversations/{conversation_id}", headers=browser_headers)
    assert deleted.status_code == 401


def test_paired_device_can_create_workspaces_and_apply_only_explicit_patch_approvals(
    logged_in: Factory, app: object
) -> None:
    web = logged_in("desktop-workspace@example.com")
    token, _ = pair_device(web, app)
    electron = TestClient(app)
    auth = {**HEADERS, "Authorization": f"Bearer {token}"}

    created = electron.post(
        "/api/workspaces", json={"name": "Workspace del IDE"}, headers=auth
    )
    assert created.status_code == 201, created.text
    workspace_id = created.json()["id"]
    assert electron.get("/api/workspaces", headers=auth).status_code == 200
    assert electron.get(f"/api/workspaces/{workspace_id}/files", headers=auth).status_code == 200

    content = "print('aplicado por el backend')\\n"
    proposed = electron.post(
        f"/api/workspaces/{workspace_id}/patches",
        json={
            "summary": "Añadir archivo de prueba",
            "operations": [{
                "operation": "add",
                "path": "main.py",
                "content": content,
                "content_sha256": hashlib.sha256(content.encode()).hexdigest(),
                "base_sha256": None,
                "reason": "Prueba de permisos de dispositivo",
            }],
        },
        headers=auth,
    )
    assert proposed.status_code == 201, proposed.text
    patch = proposed.json()
    approved = electron.post(
        f"/api/workspaces/{workspace_id}/patches/{patch['id']}/approve",
        json={"patch_hash": patch["patch_hash"]},
        headers=auth,
    )
    assert approved.status_code == 200, approved.text
    applied = electron.post(
        f"/api/workspaces/{workspace_id}/patches/{patch['id']}/apply",
        json={"patch_hash": patch["patch_hash"]},
        headers=auth,
    )
    assert applied.status_code == 200, applied.text
    read = electron.get(
        f"/api/workspaces/{workspace_id}/files/content",
        params={"path": "main.py"},
        headers=auth,
    )
    assert read.status_code == 200
    assert read.json()["content"] == content

    instantiated = electron.post(
        "/api/factory/templates/python-cli/1.0.0/instantiate",
        json={"name": "CLI de escritorio"},
        headers=auth,
    )
    assert instantiated.status_code == 201, instantiated.text


def test_paired_device_cannot_approve_patches_without_apply_scope(
    logged_in: Factory, app: object, database
) -> None:
    web = logged_in("desktop-no-apply@example.com")
    token, device_id = pair_device(web, app)
    with database.connect() as db:
        db.execute(
            "UPDATE desktop_devices SET scopes = "
            "'chat:write,conversations:read,workspaces:read,workspaces:write,patches:propose,factory:instantiate' "
            "WHERE id = ?",
            (device_id,),
        )
    electron = TestClient(app)
    auth = {**HEADERS, "Authorization": f"Bearer {token}"}
    created = electron.post(
        "/api/workspaces", json={"name": "Sin permiso de aplicar"}, headers=auth
    )
    assert created.status_code == 201
    workspace_id = created.json()["id"]
    content = "x = 1\\n"
    patch = electron.post(
        f"/api/workspaces/{workspace_id}/patches",
        json={
            "summary": "Añadir archivo",
            "operations": [{
                "operation": "add", "path": "x.py", "content": content,
                "content_sha256": hashlib.sha256(content.encode()).hexdigest(),
                "base_sha256": None, "reason": "Prueba de scope",
            }],
        },
        headers=auth,
    )
    assert patch.status_code == 201
    approval = electron.post(
        f"/api/workspaces/{workspace_id}/patches/{patch.json()['id']}/approve",
        json={"patch_hash": patch.json()["patch_hash"]},
        headers=auth,
    )
    assert approval.status_code == 403
