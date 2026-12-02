"""Endpoints de emparejamiento para instalaciones NEXARO IDE."""

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from nexaro_api.deps import Ctx, CurrentUser, client_ip, validate_origin
from nexaro_core.audit import record_event
from nexaro_core.device_auth import (
    approve_pairing,
    authenticate_device,
    consume_pairing,
    get_pairing_request,
    list_devices,
    revoke_device,
    start_pairing,
)

router = APIRouter(prefix="/api/desktop", tags=["desktop-auth"])


def _validate_desktop_client(request: Request, ctx: Ctx) -> None:
    """Solo Electron Main puede iniciar o consumir pairing: sin Origin y con marcador propio."""
    if request.headers.get("origin") is not None:
        validate_origin(request, ctx)
        raise HTTPException(status_code=403, detail="El pairing solo admite llamadas sin Origin")
    if request.headers.get("x-nexaro-desktop") != "1":
        raise HTTPException(status_code=403, detail="Cliente de escritorio no válido")


class PairingStartRequest(BaseModel):
    device_name: str = Field(min_length=1, max_length=80)


class PairingInspectRequest(BaseModel):
    approval_token: str = Field(min_length=32, max_length=128)


class PairingApproveRequest(BaseModel):
    approval_token: str = Field(min_length=32, max_length=128)


class PairingConsumeRequest(BaseModel):
    pairing_id: str = Field(min_length=36, max_length=36)
    verifier: str = Field(min_length=32, max_length=128)


def _device_identity(request: Request, ctx: Any) -> dict[str, Any]:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    identity = None
    if scheme.lower() == "bearer" and token:
        with ctx.database.connect() as db:
            identity = authenticate_device(db, token.strip())
    if identity is None:
        raise HTTPException(
            status_code=401,
            detail="Credencial de dispositivo no válida",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return identity


@router.post("/pairings", status_code=201)
def begin_pairing(body: PairingStartRequest, request: Request, ctx: Ctx) -> dict[str, Any]:
    _validate_desktop_client(request, ctx)
    key = f"desktop-pairing-start:{client_ip(request)}"
    if ctx.ip_limiter.is_limited(key):
        raise HTTPException(status_code=429, detail="Demasiadas solicitudes. Inténtalo más tarde.")
    with ctx.database.connect() as db:
        pairing = start_pairing(db, body.device_name)
        record_event(
            db,
            "desktop.pairing_start",
            "success",
            ip=client_ip(request),
            target_type="desktop_pairing",
            target_id=pairing["pairing_id"],
            details={"device_name": body.device_name},
        )
    ctx.ip_limiter.record(key)
    return pairing


@router.post("/pairings/consume")
def poll_pairing(body: PairingConsumeRequest, request: Request, ctx: Ctx) -> dict[str, Any]:
    _validate_desktop_client(request, ctx)
    key = f"desktop-pairing:{client_ip(request)}"
    if ctx.ip_limiter.is_limited(key):
        raise HTTPException(status_code=429, detail="Demasiados intentos. Inténtalo más tarde.")
    with ctx.database.connect() as db:
        result = consume_pairing(db, body.pairing_id, body.verifier)
        if result["status"] == "authorized":
            device = db.execute(
                "SELECT user_id FROM desktop_devices WHERE id = ?",
                (result["device_id"],),
            ).fetchone()
            record_event(
                db,
                "desktop.device_created",
                "success",
                actor_user_id=device["user_id"] if device else None,
                target_type="desktop_device",
                target_id=result["device_id"],
                details={"pairing_id": body.pairing_id},
            )
    if result["status"] == "invalid":
        ctx.ip_limiter.record(key)
        raise HTTPException(status_code=401, detail="Solicitud de emparejamiento no válida")
    return result


@router.post("/pairings/inspect")
def inspect_pairing(
    body: PairingInspectRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    key = f"desktop-pairing-inspect:{user['id']}:{client_ip(request)}"
    if ctx.ip_limiter.is_limited(key):
        raise HTTPException(status_code=429, detail="Demasiadas solicitudes. Inténtalo más tarde.")
    with ctx.database.connect() as db:
        result = get_pairing_request(db, body.approval_token)
    if result is None:
        ctx.ip_limiter.record(key)
        raise HTTPException(status_code=404, detail="Solicitud no válida o caducada")
    ctx.ip_limiter.record(key)
    return result


@router.post("/pairings/approve")
def approve(
    body: PairingApproveRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    key = f"desktop-pairing-approve:{user['id']}:{client_ip(request)}"
    if ctx.ip_limiter.is_limited(key):
        raise HTTPException(status_code=429, detail="Demasiados intentos. Inténtalo más tarde.")
    result = None
    with ctx.database.connect() as db:
        result = approve_pairing(db, user["id"], body.approval_token)
        if result is None:
            record_event(
                db,
                "desktop.pairing_approve",
                "failure",
                actor_user_id=user["id"],
                ip=client_ip(request),
            )
        else:
            record_event(
                db,
                "desktop.pairing_approve",
                "success",
                actor_user_id=user["id"],
                target_type="desktop_pairing",
                target_id=result["pairing_id"],
                ip=client_ip(request),
                details={"device_name": result["device_name"]},
            )
    if result is None:
        ctx.ip_limiter.record(key)
        raise HTTPException(status_code=404, detail="Solicitud no válida o caducada")
    return result


@router.get("/devices")
def devices(user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    with ctx.database.connect() as db:
        return {"devices": list_devices(db, user["id"])}


@router.delete("/devices/{device_id}", status_code=204)
def revoke(device_id: str, request: Request, user: CurrentUser, ctx: Ctx) -> None:
    validate_origin(request, ctx)
    with ctx.database.connect() as db:
        if not revoke_device(db, user["id"], device_id):
            raise HTTPException(status_code=404, detail="Dispositivo no encontrado")
        record_event(
            db,
            "desktop.device_revoked",
            "success",
            actor_user_id=user["id"],
            target_type="desktop_device",
            target_id=device_id,
            ip=client_ip(request),
        )


@router.get("/me")
def desktop_me(request: Request, ctx: Ctx) -> dict[str, Any]:
    return _device_identity(request, ctx)
