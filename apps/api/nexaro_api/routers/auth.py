import logging
import sqlite3
from datetime import timedelta
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import JSONResponse

from nexaro_api.deps import Ctx, CurrentUser, client_ip, validate_origin
from nexaro_api.email import send_password_reset_email
from nexaro_api.schemas import (
    LoginRequest,
    PasswordChangeRequest,
    PasswordResetConfirmRequest,
    PasswordResetRequest,
    RegisterRequest,
)
from nexaro_core.audit import pseudonymize, record_event
from nexaro_core.config import Settings
from nexaro_core.identity import (
    authenticate,
    change_password,
    create_password_reset_token,
    create_session,
    create_user,
    get_registration_enabled,
    get_session_user,
    reset_password_with_token,
    revoke_other_sessions,
    revoke_session,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])
logger = logging.getLogger("nexaro.auth")


def _send_reset_email(settings: Settings, recipient: str, reset_url: str) -> None:
    try:
        send_password_reset_email(settings, recipient, reset_url)
    except Exception:
        # No registrar la dirección, el token ni el enlace. El usuario puede volver a pedirlo.
        logger.exception("No se pudo enviar el correo de recuperación")


@router.post("/register", status_code=201)
def register(request: Request, credentials: RegisterRequest, ctx: Ctx) -> dict[str, Any]:
    validate_origin(request, ctx)
    ip = client_ip(request)
    error: HTTPException | None = None
    user_id = ""

    # Los errores se lanzan DESPUÉS del bloque: lanzar dentro revertiría el evento de auditoría.
    with ctx.database.connect() as db:
        if not get_registration_enabled(db):
            record_event(db, "auth.register", "denied", ip=ip, details={"reason": "closed"})
            error = HTTPException(status_code=403, detail="El registro público está desactivado")
        else:
            try:
                user_id = create_user(db, credentials.email, credentials.password, approved=False)
            except ValueError as exc:
                error = HTTPException(status_code=400, detail=str(exc))
            except sqlite3.IntegrityError:
                error = HTTPException(status_code=409, detail="Ya existe una cuenta con ese correo")
            if error is None:
                record_event(
                    db, "auth.register", "success", target_type="user", target_id=user_id, ip=ip
                )
            else:
                record_event(
                    db, "auth.register", "failure", ip=ip, details={"status": error.status_code}
                )

    if error is not None:
        raise error

    return {
        "created": True,
        "user_id": user_id,
        "approval_status": "pending",
        "message": "La cuenta está pendiente de aprobación",
    }


@router.post("/login")
def login(request: Request, credentials: LoginRequest, ctx: Ctx) -> JSONResponse:
    # `def` (no `async def`): scrypt es CPU y bloquearía el event loop; así corre en el threadpool.
    validate_origin(request, ctx)
    ip = client_ip(request)
    email_ref = pseudonymize(credentials.email)
    ip_key, email_key = f"ip:{ip}", f"email:{credentials.email.strip().lower()}"
    limiter, ip_limiter = ctx.limiter, ctx.ip_limiter

    if ip_limiter.is_limited(ip_key) or limiter.is_limited(email_key):
        raise HTTPException(status_code=429, detail="Demasiados intentos. Inténtalo más tarde.")

    with ctx.database.connect() as db:
        user = authenticate(db, credentials.email, credentials.password)
        token = ""
        if user is None:
            record_event(db, "auth.login", "failure", target_id=email_ref, ip=ip)
        else:
            token = create_session(
                db, user["id"], lifetime=timedelta(seconds=ctx.settings.session_max_age_seconds)
            )
            record_event(db, "auth.login", "success", actor_user_id=user["id"], ip=ip)

    if user is None:
        ip_limiter.record(ip_key)
        limiter.record(email_key)
        if limiter.is_limited(email_key) or ip_limiter.is_limited(ip_key):
            # Una sola vez, al cruzar el umbral: evita que un ataque llene la auditoría.
            with ctx.database.connect() as db:
                record_event(db, "auth.lockout", "denied", target_id=email_ref, ip=ip)
        raise HTTPException(status_code=401, detail="Credenciales incorrectas")

    # Solo se limpia el contador de la cuenta. Si un login válido reiniciara el de la IP,
    # quien tenga una cuenta propia podría intercalar accesos para seguir adivinando.
    limiter.clear(email_key)

    response = JSONResponse(
        {
            "authenticated": True,
            "user": {"id": user["id"], "email": user["email"], "role": user["role"]},
        }
    )
    response.set_cookie(
        key=ctx.settings.cookie_name,
        value=token,
        max_age=ctx.settings.session_max_age_seconds,
        httponly=True,
        secure=ctx.settings.cookie_secure,
        samesite="strict",
        path="/",
    )
    return response


@router.post("/password/forgot")
def request_password_reset(
    request: Request,
    payload: PasswordResetRequest,
    background_tasks: BackgroundTasks,
    ctx: Ctx,
) -> dict[str, str]:
    """Solicita un enlace sin revelar si el correo existe."""
    validate_origin(request, ctx)
    ip = client_ip(request)
    ip_key = f"password-reset-ip:{ip}"
    if ctx.ip_limiter.is_limited(ip_key):
        raise HTTPException(
            status_code=429,
            detail="Demasiadas solicitudes. Inténtalo más tarde.",
            headers={"Retry-After": "60"},
        )
    ctx.ip_limiter.record(ip_key)

    normalized_email = payload.email.strip().lower()
    email_key = f"password-reset:{pseudonymize(normalized_email)}"
    email_limited = ctx.limiter.is_limited(email_key)
    ctx.limiter.record(email_key)

    # La misma respuesta se devuelve para cuentas inexistentes, inactivas y solicitudes limitadas.
    if not email_limited and ctx.settings.smtp_host:
        with ctx.database.connect() as db:
            user = db.execute(
                """
                SELECT id, email FROM users
                WHERE email = ? COLLATE NOCASE
                  AND is_active = 1 AND approval_status = 'approved'
                LIMIT 1
                """,
                (normalized_email,),
            ).fetchone()
            token = (
                create_password_reset_token(db, user["id"], lifetime=timedelta(minutes=15))
                if user is not None
                else None
            )

        if user is not None and token is not None:
            reset_url = (
                f"{ctx.settings.app_base_url.rstrip('/')}/#/reset-password"
                f"?token={quote(token, safe='')}"
            )
            background_tasks.add_task(_send_reset_email, ctx.settings, user["email"], reset_url)

    with ctx.database.connect() as db:
        record_event(
            db,
            "auth.password_reset.request",
            "success",
            target_type="account",
            target_id=pseudonymize(normalized_email),
            ip=ip,
        )
    return {
        "message": (
            "Si la dirección corresponde a una cuenta activa, recibirás instrucciones "
            "para restablecer la contraseña."
        )
    }


@router.post("/password/reset")
def confirm_password_reset(
    request: Request, payload: PasswordResetConfirmRequest, ctx: Ctx
) -> dict[str, bool]:
    """Consume un token de recuperación y revoca todas las sesiones del usuario."""
    validate_origin(request, ctx)
    ip = client_ip(request)
    ip_key = f"password-reset-confirm:{ip}"
    if ctx.ip_limiter.is_limited(ip_key):
        raise HTTPException(
            status_code=429,
            detail="Demasiados intentos. Inténtalo más tarde.",
            headers={"Retry-After": "60"},
        )
    ctx.ip_limiter.record(ip_key)

    with ctx.database.connect() as db:
        try:
            changed = reset_password_with_token(db, payload.token, payload.new_password)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        record_event(
            db,
            "auth.password_reset.complete",
            "success" if changed else "failure",
            ip=ip,
        )
    if not changed:
        raise HTTPException(status_code=400, detail="El enlace no es válido o ha caducado")
    return {"changed": True}


@router.get("/me")
def me(user: CurrentUser) -> dict[str, Any]:
    return {"authenticated": True, "user": user}


@router.post("/logout")
def logout(request: Request, ctx: Ctx) -> JSONResponse:
    validate_origin(request, ctx)
    token = request.cookies.get(ctx.settings.cookie_name)

    if token:
        with ctx.database.connect() as db:
            user = get_session_user(db, token)
            if revoke_session(db, token):
                record_event(
                    db,
                    "auth.logout",
                    "success",
                    actor_user_id=user["id"] if user else None,
                    ip=client_ip(request),
                )

    response = JSONResponse({"authenticated": False})
    response.delete_cookie(
        key=ctx.settings.cookie_name,
        path="/",
        httponly=True,
        secure=ctx.settings.cookie_secure,
        samesite="strict",
    )
    return response


@router.post("/password")
def change_own_password(
    request: Request, payload: PasswordChangeRequest, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    """Cambio de contraseña del propio usuario. Exige la actual, cierra las demás sesiones y se
    limita como el login (5 intentos fallidos por cuenta y ventana) para que una sesión robada no
    sirva para adivinar la contraseña. `def`: scrypt es CPU."""
    validate_origin(request, ctx)
    key = f"password:{user['id']}"
    if ctx.limiter.is_limited(key):
        raise HTTPException(status_code=429, detail="Demasiados intentos. Inténtalo más tarde.")
    error: HTTPException | None = None
    revoked = 0
    with ctx.database.connect() as db:
        try:
            changed = change_password(
                db, user["id"], payload.current_password, payload.new_password
            )
        except ValueError as exc:
            changed, error = False, HTTPException(status_code=400, detail=str(exc))
        if error is None and not changed:
            error = HTTPException(status_code=403, detail="La contraseña actual no es correcta")
        if changed:
            revoked = revoke_other_sessions(
                db, user["id"], request.cookies[ctx.settings.cookie_name]
            )
        record_event(
            db,
            "auth.password_change",
            "success" if changed else "failure",
            actor_user_id=user["id"],
            ip=client_ip(request),
            details={"other_sessions_revoked": revoked} if changed else None,
        )
    if error is not None:
        if error.status_code == 403:
            ctx.limiter.record(key)
        raise error
    ctx.limiter.clear(key)
    return {"changed": True, "other_sessions_revoked": revoked}
