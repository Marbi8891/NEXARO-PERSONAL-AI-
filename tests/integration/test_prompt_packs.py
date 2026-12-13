"""Prompt Packs M1: manifiestos, aislamiento, conflictos e idempotencia."""

from collections.abc import Callable

from fastapi.testclient import TestClient

from tests.conftest import ORIGIN

HEADERS = {"Origin": ORIGIN}
Factory = Callable[..., TestClient]
PROMPT = {
    "name": "Pack demo",
    "category": "Pruebas",
    "description": "Prompt de prueba",
    "tags": ["packs"],
    "system_prompt": "Responde con precisión.",
    "user_template": "Analiza {{texto}}",
    "variables": [{"name": "texto", "required": True}],
}


def org_client(logged_in: Factory, slug: str) -> tuple[TestClient, str]:
    # Cada organización de prueba necesita una identidad única en la BD compartida.
    client = logged_in(f"{slug}@example.com", role="admin")
    response = client.post("/api/organizations", json={"name": slug, "slug": slug}, headers=HEADERS)
    assert response.status_code == 201, response.text
    return client, str(response.json()["id"])


def create_prompt(client: TestClient, org: str, name: str = "Pack demo") -> dict:
    response = client.post(
        f"/api/organizations/{org}/prompts",
        json={**PROMPT, "name": name},
        headers=HEADERS,
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


def test_official_pack_catalogue_and_install_are_idempotent(logged_in: Factory) -> None:
    client, org = org_client(logged_in, "official-packs")
    catalogue = client.get("/api/prompt-catalogue/packs")
    assert catalogue.status_code == 200
    packs = catalogue.json()["items"]
    assert len(packs) == 8
    assert {p["id"] for p in packs} >= {
        "official.desarrollo-de-software",
        "official.ciberseguridad",
    }

    official_pack_id = "official.desarrollo-de-software"
    path = f"/api/organizations/{org}/prompts/packs/official/{official_pack_id}/install"
    first = client.post(path, json={"conflict_strategy": "skip"}, headers=HEADERS)
    second = client.post(path, json={"conflict_strategy": "skip"}, headers=HEADERS)
    assert first.status_code == second.status_code == 200
    assert first.json()["installed_now"] is True
    assert len(first.json()["installed_prompt_ids"]) == 20
    assert second.json()["installed_now"] is False
    assert second.json()["installed_prompt_ids"] == first.json()["installed_prompt_ids"]
    assert client.get(f"/api/organizations/{org}/prompts").json()["total"] == 20

    catalogue = client.get(
        "/api/prompt-catalogue", params={"category": "Desarrollo de software"}
    ).json()
    catalogue_id = catalogue["items"][0]["id"]
    individual_install = client.post(
        f"/api/organizations/{org}/prompts/install",
        json={"catalogue_id": catalogue_id},
        headers=HEADERS,
    )
    assert individual_install.status_code == 201
    assert client.get(f"/api/organizations/{org}/prompts").json()["total"] == 20


def test_organization_pack_export_import_and_install(logged_in: Factory) -> None:
    source, source_org = org_client(logged_in, "pack-source")
    prompt = create_prompt(source, source_org)
    created = source.post(
        f"/api/organizations/{source_org}/prompts/packs",
        json={"name": "Pack de equipo", "description": "Compartido", "prompt_ids": [prompt["id"]]},
        headers=HEADERS,
    )
    assert created.status_code == 201, created.text
    pack = created.json()
    assert pack["source"] == "organization" and pack["prompt_count"] == 1

    exported = source.get(f"/api/organizations/{source_org}/prompts/packs/{pack['id']}/export")
    assert exported.status_code == 200
    manifest = exported.json()
    assert manifest["schema_version"] == "1.0"
    assert manifest["pack"]["version"] == "1.0.0"
    assert manifest["prompts"][0]["user_template"] == PROMPT["user_template"]

    target, target_org = org_client(logged_in, "pack-target")
    imported = target.post(
        f"/api/organizations/{target_org}/prompts/packs/import",
        json={"manifest": manifest},
        headers=HEADERS,
    )
    assert imported.status_code == 201, imported.text
    duplicate_import = target.post(
        f"/api/organizations/{target_org}/prompts/packs/import",
        json={"manifest": manifest},
        headers=HEADERS,
    )
    assert duplicate_import.status_code == 409

    path = f"/api/organizations/{target_org}/prompts/packs/{pack['id']}/{pack['version']}/install"
    installed = target.post(path, json={"conflict_strategy": "skip"}, headers=HEADERS)
    again = target.post(path, json={"conflict_strategy": "skip"}, headers=HEADERS)
    assert installed.status_code == again.status_code == 200
    assert installed.json()["installed_now"] is True
    assert len(installed.json()["installed_prompt_ids"]) == 1
    assert again.json()["installed_now"] is False


def test_pack_conflict_policy_is_explicit(logged_in: Factory) -> None:
    source, source_org = org_client(logged_in, "conflict-source")
    prompt = create_prompt(source, source_org)
    pack = source.post(
        f"/api/organizations/{source_org}/prompts/packs",
        json={"name": "Conflictos", "prompt_ids": [prompt["id"]]},
        headers=HEADERS,
    ).json()
    manifest = source.get(
        f"/api/organizations/{source_org}/prompts/packs/{pack['id']}/export"
    ).json()

    target, target_org = org_client(logged_in, "conflict-target")
    target.post(
        f"/api/organizations/{target_org}/prompts/packs/import",
        json={"manifest": manifest},
        headers=HEADERS,
    )
    create_prompt(target, target_org, "Pack demo")

    path = f"/api/organizations/{target_org}/prompts/packs/{pack['id']}/{pack['version']}/install"
    skipped = target.post(path, json={"conflict_strategy": "skip"}, headers=HEADERS)
    assert skipped.status_code == 200
    assert skipped.json()["installed_prompt_ids"] == []
    assert skipped.json()["skipped_prompt_names"] == ["Pack demo"]

    # La instalación anterior queda registrada como idempotente. Para probar la otra política,
    # se importa una nueva versión semántica del mismo pack.
    manifest["pack"]["version"] = "1.0.1"
    imported = target.post(
        f"/api/organizations/{target_org}/prompts/packs/import",
        json={"manifest": manifest},
        headers=HEADERS,
    )
    assert imported.status_code == 201
    duplicate_path = f"/api/organizations/{target_org}/prompts/packs/{pack['id']}/1.0.1/install"
    duplicated = target.post(
        duplicate_path, json={"conflict_strategy": "duplicate"}, headers=HEADERS
    )
    assert duplicated.status_code == 200
    assert len(duplicated.json()["installed_prompt_ids"]) == 1
    prompt_list = target.get(f"/api/organizations/{target_org}/prompts").json()["items"]
    names = [p["name"] for p in prompt_list]
    assert "Pack demo (copia)" in names


def test_invalid_manifest_is_rejected_without_persisting(logged_in: Factory) -> None:
    client, org = org_client(logged_in, "invalid-pack")
    response = client.post(
        f"/api/organizations/{org}/prompts/packs/import",
        json={"manifest": {"schema_version": "9.0", "pack": {}, "prompts": []}},
        headers=HEADERS,
    )
    assert response.status_code == 422
    forged_official = {
        "schema_version": "1.0",
        "pack": {
            "id": "official.injected",
            "name": "Pack oficial falso",
            "description": "",
            "version": "1.0.0",
            "author": "untrusted",
        },
        "prompts": [PROMPT],
    }
    reserved = client.post(
        f"/api/organizations/{org}/prompts/packs/import",
        json={"manifest": forged_official},
        headers=HEADERS,
    )
    assert reserved.status_code == 422
    assert client.get(f"/api/organizations/{org}/prompts/packs").json()["items"] == []


def test_null_source_ids_round_trip_and_install(logged_in: Factory) -> None:
    client, org = org_client(logged_in, "null-source-id")
    manifest = {
        "schema_version": "1.0",
        "pack": {
            "id": "org.null-source-id",
            "name": "Pack sin source id",
            "description": "",
            "version": "1.0.0",
            "author": "tests",
        },
        "prompts": [{**PROMPT, "source_id": None}],
    }
    imported = client.post(
        f"/api/organizations/{org}/prompts/packs/import",
        json={"manifest": manifest},
        headers=HEADERS,
    )
    assert imported.status_code == 201, imported.text

    exported = client.get(
        f"/api/organizations/{org}/prompts/packs/{manifest['pack']['id']}/export"
    )
    assert exported.status_code == 200, exported.text
    assert exported.json()["prompts"][0]["source_id"] is None

    installed = client.post(
        f"/api/organizations/{org}/prompts/packs/{manifest['pack']['id']}/1.0.0/install",
        json={"conflict_strategy": "skip"},
        headers=HEADERS,
    )
    assert installed.status_code == 200, installed.text
    assert len(installed.json()["installed_prompt_ids"]) == 1


def test_manifest_with_non_object_variable_returns_validation_error(logged_in: Factory) -> None:
    client, org = org_client(logged_in, "invalid-variable")
    manifest = {
        "schema_version": "1.0",
        "pack": {
            "id": "org.invalid-variable",
            "name": "Pack variable inválida",
            "description": "",
            "version": "1.0.0",
            "author": "tests",
        },
        "prompts": [{**PROMPT, "variables": ["not-an-object"]}],
    }
    response = client.post(
        f"/api/organizations/{org}/prompts/packs/import",
        json={"manifest": manifest},
        headers=HEADERS,
    )
    assert response.status_code == 422, response.text


def test_reserved_exact_official_pack_id_is_rejected(logged_in: Factory) -> None:
    client, org = org_client(logged_in, "reserved-official-id")
    manifest = {
        "schema_version": "1.0",
        "pack": {
            "id": "official",
            "name": "Pack reservado",
            "description": "",
            "version": "1.0.0",
            "author": "tests",
        },
        "prompts": [PROMPT],
    }
    response = client.post(
        f"/api/organizations/{org}/prompts/packs/import",
        json={"manifest": manifest},
        headers=HEADERS,
    )
    assert response.status_code == 422, response.text


def test_official_pack_can_be_exported_as_portable_manifest(logged_in: Factory) -> None:
    client = logged_in("official-export@example.com", role="admin")
    response = client.get("/api/prompt-catalogue/packs/official.desarrollo-de-software/export")
    assert response.status_code == 200, response.text
    manifest = response.json()
    assert manifest["pack"]["id"] == "official.desarrollo-de-software"
    assert len(manifest["prompts"]) == 20


def test_pack_access_is_scoped_to_organization(logged_in: Factory) -> None:
    owner, org_a = org_client(logged_in, "pack-tenant-a")
    prompt = create_prompt(owner, org_a)
    pack = owner.post(
        f"/api/organizations/{org_a}/prompts/packs",
        json={"name": "Privado", "prompt_ids": [prompt["id"]]},
        headers=HEADERS,
    ).json()
    other = owner.post(
        "/api/organizations", json={"name": "Tenant B", "slug": "pack-tenant-b"}, headers=HEADERS
    ).json()["id"]
    assert owner.get(f"/api/organizations/{other}/prompts/packs").json()["items"] == []
    assert (
        owner.get(f"/api/organizations/{other}/prompts/packs/{pack['id']}/export").status_code
        == 404
    )
    assert (
        owner.post(
            f"/api/organizations/{other}/prompts/packs",
            json={"name": "Robo", "prompt_ids": [prompt["id"]]},
            headers=HEADERS,
        ).status_code
        == 422
    )
