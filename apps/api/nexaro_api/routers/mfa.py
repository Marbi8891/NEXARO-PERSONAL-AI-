"""MFA (ADR-0056): TOTP, códigos de recuperación y paso de verificación tras la contraseña.

Las rutas que deben funcionar ANTES de completar el MFA (alta, verificación, recuperación) usan
`CurrentSession`; las que lo desactivan o regeneran códigos exigen la sesión completa
(`FullSession`) y una reautenticación reciente. Nunca se registra un código ni un secreto.
"""

import logging
import sqlite3
from typing import Any

import segno
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import JSONResponse

from nexaro_api.deps import (
    Ctx,
    CurrentSession,
    FullSession,
    client_ip,
    require_recent_reauth,
    validate_origin,
)
from nexaro_api.iam import mfa_state_of, notify, set_session_cookie
from nexaro_api.schemas import MfaCodeRequest, MfaDisableRequest
from nexaro_core.audit import record_event
from nexaro_core.identity import (
    MFA_REQUIRED,
    MfaError,
    SessionInfo,
    confirm_totp,
    delete_recovery_codes,
    disable_totp,
    elevate_session,
    generate_recovery_codes,
    mfa_required_reason,
    mfa_status,
    start_totp_enrollment,
    use_recovery_code,
    verify_totp,
    verify_user_password,
)
from nexaro_core.identity.totp import SecretCipher, TotpKeyError, provisioning_uri

logger = logging.getLogger("nexaro.iam")

router = APIRouter(prefix="/api/auth/mfa", tags=["mfa"])

TOO_MANY = HTTPException(status_code=429, detail="Demasiados intentos. Inténtalo más tarde.")
TOTP_KEY_MESSAGE = (
    "El servidor no puede comprobar los códigos de tu app autenticadora. Entra con un código de "
    "recuperación o una passkey y avisa al administrador."
)


def _limit_key(session: SessionInfo) -> str:
    return f"mfa:{session.user_id}"


def _check_limit(ctx: Any, session: SessionInfo) -> None:
    if ctx.limiter.is_limited(_limit_key(session)):
        raise TOO_MANY


def _failed_attempt(ctx: Any, session: SessionInfo, request: Request) -> None:
    key = _limit_key(session)
    ctx.limiter.record(key)
    if ctx.limiter.is_limited(key):
        with ctx.database.connect() as db:
            record_event(
                db, "mfa.lockout", "denied", actor_user_id=session.user_id, ip=client_ip(request)
            )


def _totp_key_mismatch(user_id: str) -> None:
    logger.error(
        "totp_key_mismatch: la clave TOTP del servidor no descifra el secreto guardado "
        "(docs/iam/CONFIGURATION.md)",
        extra={"fields": {"user_id": user_id}},
    )


def _verify_totp_if_readable(
    db: sqlite3.Connection, user_id: str, cipher: SecretCipher, code: str
) -> bool:
    """Con la clave perdida, un código de recuperación debe seguir pudiendo quitar el TOTP."""
    try:
        return verify_totp(db, user_id, cipher, code)
    except TotpKeyError:
        _totp_key_mismatch(user_id)
        return False


def _elevated(ctx: Any, session: SessionInfo, body: dict[str, Any]) -> JSONResponse:
    """Sube la sesión a aal2 rotando el token y devuelve la respuesta con la cookie nueva."""
    with ctx.database.connect() as db:
        token = elevate_session(db, session.session_id)
    response = JSONResponse(body)
    set_session_cookie(response, ctx.settings, token)
    return response


@router.get("")
def status(session: CurrentSession, ctx: Ctx) -> dict[str, Any]:
    """Estado MFA del propio usuario (sin secretos). Disponible antes de completar el MFA."""
    with ctx.database.connect() as db:
        current = mfa_status(db, session.user_id)
    return {
        "state": mfa_state_of(session, ctx.settings),
        "aal": session.aal,
        "totp": current.totp,
        "passkeys": current.passkeys,
        "recovery_codes_remaining": current.recovery_codes,
        "required_reason": mfa_required_reason(
            role=session.role,
            has_factor=current.has_factor,
            platform_required=session.platform_mfa_required,
            required_for_admins=ctx.settings.iam_mfa_required_for_admins,
        ),
    }


@router.post("/totp/setup")
def totp_setup(request: Request, session: CurrentSession, ctx: Ctx) -> dict[str, Any]:
    """Empieza el alta de una app autenticadora: devuelve el secreto y su QR, una sola vez."""
    validate_origin(request, ctx)
    if mfa_state_of(session, ctx.settings) == MFA_REQUIRED:
        raise HTTPException(status_code=403, detail="Verifica primero tu segundo factor actual")
    require_recent_reauth(ctx, session)
    cipher = ctx.totp_keys.cipher()
    try:
        with ctx.database.connect() as db:
            secret = start_totp_enrollment(db, session.user_id, cipher)
    except MfaError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    uri = provisioning_uri(secret, session.email)
    return {
        "secret": secret,
        "otpauth_uri": uri,
        "qr": segno.make(uri, error="m").svg_data_uri(scale=5, border=2),
    }


@router.post("/totp/confirm")
def totp_confirm(
    request: Request, payload: MfaCodeRequest, session: CurrentSession, ctx: Ctx
) -> JSONResponse:
    """Activa el TOTP con el primer código, entrega códigos de recuperación y sube la sesión."""
    validate_origin(request, ctx)
    if mfa_state_of(session, ctx.settings) == MFA_REQUIRED:
        raise HTTPException(status_code=403, detail="Verifica primero tu segundo factor actual")
    _check_limit(ctx, session)
    cipher = ctx.totp_keys.cipher()
    codes: list[str] = []
    with ctx.database.connect() as db:
        ok = confirm_totp(db, session.user_id, cipher, payload.code)
        if ok and mfa_status(db, session.user_id).recovery_codes == 0:
            codes = generate_recovery_codes(db, session.user_id)
        record_event(
            db,
            "mfa.totp_enabled",
            "success" if ok else "failure",
            actor_user_id=session.user_id,
            ip=client_ip(request),
        )
    if not ok:
        _failed_attempt(ctx, session, request)
        raise HTTPException(status_code=400, detail="El código no es correcto o ha caducado")
    ctx.limiter.clear(_limit_key(session))
    return _elevated(ctx, session, {"enabled": True, "recovery_codes": codes})


@router.post("/verify")
def verify(
    request: Request, payload: MfaCodeRequest, session: CurrentSession, ctx: Ctx
) -> JSONResponse:
    """Segundo paso del login con la app autenticadora."""
    validate_origin(request, ctx)
    _check_limit(ctx, session)
    cipher = ctx.totp_keys.cipher()
    ok = key_mismatch = False
    with ctx.database.connect() as db:
        try:
            ok = verify_totp(db, session.user_id, cipher, payload.code)
        except TotpKeyError:
            key_mismatch = True
        record_event(
            db,
            "mfa.verify",
            "success" if ok else "failure",
            actor_user_id=session.user_id,
            ip=client_ip(request),
            details={"method": "totp", **({"reason": "key_mismatch"} if key_mismatch else {})},
        )
    if key_mismatch:  # no es un fallo del usuario: no gasta sus intentos
        _totp_key_mismatch(session.user_id)
        raise HTTPException(status_code=503, detail=TOTP_KEY_MESSAGE)
    if not ok:
        _failed_attempt(ctx, session, request)
        raise HTTPException(status_code=401, detail="El código no es correcto o ya se ha usado")
    ctx.limiter.clear(_limit_key(session))
    return _elevated(ctx, session, {"verified": True})


@router.post("/recovery")
def recovery(
    request: Request,
    payload: MfaCodeRequest,
    session: CurrentSession,
    ctx: Ctx,
    background: BackgroundTasks,
) -> JSONResponse:
    """Segundo paso con un código de recuperación (un solo uso). Avisa de cuántos quedan."""
    validate_origin(request, ctx)
    _check_limit(ctx, session)
    with ctx.database.connect() as db:
        ok = use_recovery_code(db, session.user_id, payload.code)
        remaining = mfa_status(db, session.user_id).recovery_codes
        record_event(
            db,
            "mfa.recovery_code_used",
            "success" if ok else "failure",
            actor_user_id=session.user_id,
            ip=client_ip(request),
            details={"remaining": remaining} if ok else None,
        )
    if not ok:
        _failed_attempt(ctx, session, request)
        raise HTTPException(status_code=401, detail="El código no es válido o ya se ha usado")
    ctx.limiter.clear(_limit_key(session))
    notify(
        ctx.mail,
        background,
        session.email,
        "Se ha usado un código de recuperación",
        [f"Se ha entrado en tu cuenta con un código de recuperación. Te quedan {remaining}."],
    )
    return _elevated(ctx, session, {"verified": True, "recovery_codes_remaining": remaining})


@router.post("/disable")
def disable(
    request: Request,
    payload: MfaDisableRequest,
    session: FullSession,
    ctx: Ctx,
    background: BackgroundTasks,
) -> dict[str, Any]:
    """Desactiva la app autenticadora con verificación reforzada: contraseña + código actual
    (TOTP o de recuperación). No se permite quitar el último factor si la cuenta debe tenerlo."""
    validate_origin(request, ctx)
    _check_limit(ctx, session)
    cipher = ctx.totp_keys.cipher()
    error: HTTPException | None = None
    with ctx.database.connect() as db:
        current = mfa_status(db, session.user_id)
        reason = mfa_required_reason(
            role=session.role,
            has_factor=False,
            platform_required=session.platform_mfa_required,
            required_for_admins=ctx.settings.iam_mfa_required_for_admins,
        )
        if not current.totp:
            error = HTTPException(status_code=409, detail="No tienes una app autenticadora activa")
        elif reason is not None and current.passkeys == 0:
            # Antes de comprobar nada: así no se consume un código de recuperación en balde.
            error = HTTPException(
                status_code=409,
                detail="Tu cuenta debe tener verificación en dos pasos: registra una passkey "
                "antes de quitar la app autenticadora.",
            )
        elif not (
            verify_user_password(db, session.user_id, payload.password)
            and (
                _verify_totp_if_readable(db, session.user_id, cipher, payload.code)
                or use_recovery_code(db, session.user_id, payload.code)
            )
        ):
            error = HTTPException(status_code=403, detail="Contraseña o código incorrectos")
        else:
            disable_totp(db, session.user_id)
            if current.passkeys == 0:
                delete_recovery_codes(db, session.user_id)
        record_event(
            db,
            "mfa.totp_disabled",
            "success" if error is None else "denied" if error.status_code == 409 else "failure",
            actor_user_id=session.user_id,
            ip=client_ip(request),
        )
    if error is not None:
        if error.status_code == 403:
            _failed_attempt(ctx, session, request)
        raise error
    ctx.limiter.clear(_limit_key(session))
    notify(
        ctx.mail,
        background,
        session.email,
        "Verificación en dos pasos desactivada",
        ["Se ha desactivado la aplicación autenticadora de tu cuenta."],
    )
    return {"disabled": True}


@router.post("/recovery-codes")
def regenerate_codes(request: Request, session: FullSession, ctx: Ctx) -> dict[str, Any]:
    """Nuevos códigos de recuperación (invalida los anteriores). Exige reautenticación reciente."""
    validate_origin(request, ctx)
    require_recent_reauth(ctx, session)
    with ctx.database.connect() as db:
        if not mfa_status(db, session.user_id).has_factor:
            raise HTTPException(status_code=409, detail="Activa antes un segundo factor")
        codes = generate_recovery_codes(db, session.user_id)
        record_event(
            db,
            "mfa.recovery_codes_regenerated",
            "success",
            actor_user_id=session.user_id,
            ip=client_ip(request),
        )
    return {"recovery_codes": codes}
