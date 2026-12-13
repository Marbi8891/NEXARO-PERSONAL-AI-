"""Passkeys (ADR-0056): registro, segundo factor y acceso sin contraseña.

- Registrar exige no tener un segundo factor pendiente y una reautenticación reciente.
- `authenticate/*` con una sesión `aal1` es el segundo factor de esa sesión. Sin sesión, es un
  acceso sin contraseña que crea una sesión `aal2` (la passkey verifica posesión + usuario).
- Borrar exige reautenticación y no deja sin factor a quien debe tenerlo.
"""

from datetime import timedelta
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from nexaro_api.deps import (
    Ctx,
    CurrentSession,
    FullSession,
    client_ip,
    require_recent_reauth,
    validate_origin,
)
from nexaro_api.iam import mfa_state_of, set_session_cookie
from nexaro_api.schemas import PasskeyAuthenticateRequest, PasskeyRegisterRequest
from nexaro_core.audit import record_event
from nexaro_core.identity import (
    MFA_REQUIRED,
    SessionInfo,
    create_iam_session,
    delete_recovery_codes,
    elevate_session,
    generate_recovery_codes,
    mfa_required_reason,
    mfa_status,
    resolve_session,
)
from nexaro_core.identity.passkeys import (
    PasskeyError,
    RelyingParty,
    authentication_options,
    delete_passkey,
    finish_authentication,
    finish_registration,
    list_passkeys,
    registration_options,
)

router = APIRouter(prefix="/api/auth/passkeys", tags=["passkeys"])


def _rp(ctx: Any) -> RelyingParty:
    settings = ctx.settings
    return RelyingParty(
        rp_id=settings.iam_webauthn_rp_id,
        name=settings.iam_webauthn_rp_name,
        origins=tuple(sorted(settings.iam_webauthn_origin)),
    )


def _optional_session(request: Request, ctx: Any) -> SessionInfo | None:
    token = request.cookies.get(ctx.settings.cookie_name)
    if not token:
        return None
    with ctx.database.connect() as db:
        return resolve_session(
            db, token, idle_timeout=timedelta(seconds=ctx.settings.iam_session_idle_timeout)
        )


def _registration_allowed(ctx: Any, session: SessionInfo) -> None:
    if mfa_state_of(session, ctx.settings) == MFA_REQUIRED:
        raise HTTPException(status_code=403, detail="Verifica primero tu segundo factor actual")
    require_recent_reauth(ctx, session)


@router.get("")
def my_passkeys(session: FullSession, ctx: Ctx) -> dict[str, Any]:
    with ctx.database.connect() as db:
        return {"passkeys": list_passkeys(db, session.user_id)}


@router.post("/register/options")
def register_options(request: Request, session: CurrentSession, ctx: Ctx) -> dict[str, Any]:
    validate_origin(request, ctx)
    _registration_allowed(ctx, session)
    try:
        with ctx.database.connect() as db:
            challenge_id, options = registration_options(
                db, _rp(ctx), user_id=session.user_id, email=session.email
            )
    except PasskeyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return {"challenge_id": challenge_id, "options": options}


@router.post("/register")
def register(
    request: Request, payload: PasskeyRegisterRequest, session: CurrentSession, ctx: Ctx
) -> JSONResponse:
    """Guarda la passkey. Si era el alta obligatoria del segundo factor, sube la sesión."""
    validate_origin(request, ctx)
    _registration_allowed(ctx, session)
    codes: list[str] = []
    error: HTTPException | None = None
    passkey: dict[str, Any] = {}
    with ctx.database.connect() as db:
        try:
            passkey = finish_registration(
                db,
                _rp(ctx),
                user_id=session.user_id,
                challenge_id=payload.challenge_id,
                credential=payload.credential,
                name=payload.name,
            )
        except PasskeyError as exc:
            error = HTTPException(status_code=400, detail=str(exc))
        if error is None and mfa_status(db, session.user_id).recovery_codes == 0:
            codes = generate_recovery_codes(db, session.user_id)
        record_event(
            db,
            "passkey.registered",
            "success" if error is None else "failure",
            actor_user_id=session.user_id,
            target_type="passkey",
            target_id=passkey.get("id"),
            ip=client_ip(request),
        )
    if error is not None:
        raise error
    body = {"passkey": passkey, "recovery_codes": codes}
    if session.aal >= 2:
        return JSONResponse(body)
    with ctx.database.connect() as db:
        token = elevate_session(db, session.session_id)
    response = JSONResponse(body)
    set_session_cookie(response, ctx.settings, token)
    return response


@router.post("/authenticate/options")
def authenticate_options(request: Request, ctx: Ctx) -> dict[str, Any]:
    validate_origin(request, ctx)
    ip_key = f"passkey-ip:{client_ip(request)}"
    if ctx.ip_limiter.is_limited(ip_key):
        raise HTTPException(status_code=429, detail="Demasiados intentos. Inténtalo más tarde.")
    session = _optional_session(request, ctx)
    try:
        with ctx.database.connect() as db:
            challenge_id, options = authentication_options(
                db, _rp(ctx), user_id=session.user_id if session else None
            )
    except PasskeyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return {"challenge_id": challenge_id, "options": options}


@router.post("/authenticate")
def authenticate(request: Request, payload: PasskeyAuthenticateRequest, ctx: Ctx) -> JSONResponse:
    validate_origin(request, ctx)
    ip = client_ip(request)
    ip_key = f"passkey-ip:{ip}"
    if ctx.ip_limiter.is_limited(ip_key):
        raise HTTPException(status_code=429, detail="Demasiados intentos. Inténtalo más tarde.")
    session = _optional_session(request, ctx)
    user_id: str | None = None
    with ctx.database.connect() as db:
        try:
            user_id = finish_authentication(
                db,
                _rp(ctx),
                challenge_id=payload.challenge_id,
                credential=payload.credential,
                user_id=session.user_id if session else None,
            )
        except PasskeyError:
            user_id = None
        record_event(
            db,
            "mfa.verify" if session else "auth.login",
            "success" if user_id else "failure",
            actor_user_id=user_id or (session.user_id if session else None),
            ip=ip,
            details={"method": "passkey"},
        )
    if user_id is None:
        ctx.ip_limiter.record(ip_key)
        raise HTTPException(status_code=401, detail="No se ha podido verificar la passkey")

    if session is not None:  # segundo factor de la sesión actual
        with ctx.database.connect() as db:
            token = elevate_session(db, session.session_id)
        response = JSONResponse({"verified": True})
    else:  # acceso sin contraseña
        with ctx.database.connect() as db:
            token, _ = create_iam_session(
                db,
                user_id,
                lifetime=timedelta(seconds=ctx.settings.session_max_age_seconds),
                aal=2,
                auth_method="passkey",
                user_agent=request.headers.get("user-agent"),
                ip=ip,
            )
            user = db.execute(
                "SELECT id, email, role FROM users WHERE id = ?", (user_id,)
            ).fetchone()
        response = JSONResponse({"authenticated": True, "user": dict(user), "mfa": "ok"})
    set_session_cookie(response, ctx.settings, token)
    return response


@router.delete("/{passkey_id}")
def remove(passkey_id: str, request: Request, session: FullSession, ctx: Ctx) -> dict[str, Any]:
    validate_origin(request, ctx)
    require_recent_reauth(ctx, session)
    error: HTTPException | None = None
    with ctx.database.connect() as db:
        current = mfa_status(db, session.user_id)
        owned = any(p["id"] == passkey_id for p in list_passkeys(db, session.user_id))
        reason = mfa_required_reason(
            role=session.role,
            has_factor=False,
            platform_required=session.platform_mfa_required,
            required_for_admins=ctx.settings.iam_mfa_required_for_admins,
        )
        if not owned:
            error = HTTPException(status_code=404, detail="Passkey no encontrada")
        elif reason is not None and not current.totp and current.passkeys <= 1:
            error = HTTPException(
                status_code=409,
                detail="Tu cuenta debe tener verificación en dos pasos: añade otro factor "
                "antes de quitar tu última passkey.",
            )
        else:
            delete_passkey(db, session.user_id, passkey_id)
            if not current.totp and current.passkeys <= 1:
                delete_recovery_codes(db, session.user_id)
            record_event(
                db,
                "passkey.removed",
                "success",
                actor_user_id=session.user_id,
                target_type="passkey",
                target_id=passkey_id,
                ip=client_ip(request),
            )
    if error is not None:
        raise error
    return {"removed": True}
