import sqlite3
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import JSONResponse

from nexaro_api.deps import (
    Ctx,
    CurrentSession,
    CurrentUser,
    FullSession,
    client_ip,
    validate_origin,
)
from nexaro_api.iam import ensure_not_breached, mfa_state_of, notify, set_session_cookie
from nexaro_api.schemas import (
    ForgotPasswordRequest,
    LoginRequest,
    PasswordChangeRequest,
    ReauthRequest,
    RegisterRequest,
    ResetPasswordRequest,
)
from nexaro_core.audit import account_events, pseudonymize, record_event
from nexaro_core.identity import (
    authenticate,
    change_password,
    create_iam_session,
    create_user,
    get_registration_enabled,
    get_session_user,
    is_new_device,
    list_user_sessions,
    mark_reauthenticated,
    resolve_session,
    revoke_session,
    revoke_session_id,
    revoke_sessions_except,
    verify_user_password,
)
from nexaro_core.identity.recovery import (
    ResetTokenError,
    create_reset_token,
    reset_password_with_token,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/register", status_code=201)
def register(request: Request, credentials: RegisterRequest, ctx: Ctx) -> dict[str, Any]:
    validate_origin(request, ctx)
    ip = client_ip(request)
    # Cada solicitud cuenta, también las correctas: frena altas en masa, el coste de Argon2 y la
    # enumeración de correos por el 409. Reserva atómica: vale con peticiones concurrentes.
    ip_key = f"register-ip:{ip}"
    reservation = ctx.ip_limiter.reserve(ip_key)
    if reservation is None:
        raise HTTPException(status_code=429, detail="Demasiadas solicitudes. Inténtalo más tarde.")
    ctx.ip_limiter.resolve(ip_key, reservation, failed=True)
    ensure_not_breached(ctx.settings, credentials.password)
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

    # Reservar IP y cuenta antes de calcular scrypt. La reserva cuenta mientras la petición
    # está en curso, por lo que peticiones concurrentes no pueden superar el límite antes de
    # registrar sus fallos.
    ip_reservation = ip_limiter.reserve(ip_key)
    if ip_reservation is None:
        raise HTTPException(status_code=429, detail="Demasiados intentos. Inténtalo más tarde.")
    email_reservation = limiter.reserve(email_key)
    if email_reservation is None:
        ip_limiter.resolve(ip_key, ip_reservation, failed=False)
        raise HTTPException(status_code=429, detail="Demasiados intentos. Inténtalo más tarde.")

    completed = False
    user = None
    token = ""
    try:
        with ctx.database.connect() as db:
            user = authenticate(db, credentials.email, credentials.password)
            if user is None:
                record_event(db, "auth.login", "failure", target_id=email_ref, ip=ip)
            else:
                user_agent = request.headers.get("user-agent")
                token, session_id = create_iam_session(
                    db,
                    user["id"],
                    lifetime=timedelta(seconds=ctx.settings.session_max_age_seconds),
                    user_agent=user_agent,
                    ip=ip,
                )
                record_event(db, "auth.login", "success", actor_user_id=user["id"], ip=ip)
                if is_new_device(db, user["id"], user_agent, exclude_session_id=session_id):
                    record_event(
                        db,
                        "auth.new_device",
                        "success",
                        actor_user_id=user["id"],
                        target_type="session",
                        target_id=session_id,
                        ip=ip,
                    )
        completed = True
    finally:
        if not completed:
            # Error inesperado del almacén: no contabilizar una contraseña fallida.
            ip_limiter.resolve(ip_key, ip_reservation, failed=False)
            limiter.resolve(email_key, email_reservation, failed=False)

    if user is None:
        ip_limiter.resolve(ip_key, ip_reservation, failed=True)
        limiter.resolve(email_key, email_reservation, failed=True)
        if limiter.is_limited(email_key) or ip_limiter.is_limited(ip_key):
            # Una sola vez, al cruzar el umbral: evita que un ataque llene la auditoría.
            with ctx.database.connect() as db:
                record_event(db, "auth.lockout", "denied", target_id=email_ref, ip=ip)
        raise HTTPException(status_code=401, detail="Credenciales incorrectas")

    ip_limiter.resolve(ip_key, ip_reservation, failed=False)
    limiter.resolve(email_key, email_reservation, failed=False)
    # Solo se limpia el contador de la cuenta. No se reinicia el de la IP: una cuenta válida
    # no debe permitir a un tercero intercalar accesos para seguir adivinando desde esa IP.
    limiter.clear(email_key)

    with ctx.database.connect() as db:
        session = resolve_session(
            db, token, idle_timeout=timedelta(seconds=ctx.settings.iam_session_idle_timeout)
        )
    response = JSONResponse(
        {
            "authenticated": True,
            "user": {"id": user["id"], "email": user["email"], "role": user["role"]},
            # ok | mfa_required | enrollment_required: el frontend decide qué pantalla mostrar,
            # pero el servidor lo aplica igual en todas las rutas (deps.get_current_user).
            "mfa": mfa_state_of(session, ctx.settings) if session else "ok",
        }
    )
    set_session_cookie(response, ctx.settings, token)
    return response


@router.get("/me")
def me(session: CurrentSession, ctx: Ctx) -> dict[str, Any]:
    """Funciona también antes de completar el MFA: el frontend necesita saber qué pedir."""
    return {
        "authenticated": True,
        "user": session.user(),
        "mfa": mfa_state_of(session, ctx.settings),
        "aal": session.aal,
    }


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
    request: Request,
    payload: PasswordChangeRequest,
    user: CurrentUser,
    session: FullSession,
    ctx: Ctx,
    background: BackgroundTasks,
) -> dict[str, Any]:
    """Cambio de contraseña del propio usuario. Exige la actual, cierra las demás sesiones y se
    limita como el login (5 intentos fallidos por cuenta y ventana) para que una sesión robada no
    sirva para adivinar la contraseña. `def`: scrypt es CPU."""
    validate_origin(request, ctx)
    key = f"password:{user['id']}"
    if ctx.limiter.is_limited(key):
        raise HTTPException(status_code=429, detail="Demasiados intentos. Inténtalo más tarde.")
    ensure_not_breached(ctx.settings, payload.new_password)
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
            revoked = revoke_sessions_except(db, user["id"], session.session_id)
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
    notify(
        ctx.mail,
        background,
        user["email"],
        "Tu contraseña ha cambiado",
        ["Se ha cambiado tu contraseña de NEXARO y se han cerrado tus otras sesiones."],
    )
    return {"changed": True, "other_sessions_revoked": revoked}


@router.get("/sessions")
def my_sessions(session: FullSession, ctx: Ctx) -> dict[str, Any]:
    """Sesiones abiertas del propio usuario, con la actual marcada."""
    with ctx.database.connect() as db:
        items = list_user_sessions(
            db,
            session.user_id,
            idle_timeout=timedelta(seconds=ctx.settings.iam_session_idle_timeout),
        )
    for item in items:
        item["current"] = item["id"] == session.session_id
    return {"sessions": items}


@router.delete("/sessions/{session_id}")
def revoke_my_session(
    session_id: str, request: Request, session: FullSession, ctx: Ctx
) -> dict[str, Any]:
    """Cierra una sesión propia. Una sesión ajena o inexistente es un 404 (no se revela)."""
    validate_origin(request, ctx)
    with ctx.database.connect() as db:
        revoked = revoke_session_id(db, session.user_id, session_id[:64])
        if revoked:
            record_event(
                db,
                "auth.session_revoke",
                "success",
                actor_user_id=session.user_id,
                target_type="session",
                target_id=session_id,
                ip=client_ip(request),
            )
    if not revoked:
        raise HTTPException(status_code=404, detail="Sesión no encontrada")
    return {"revoked": True, "current": session_id == session.session_id}


@router.post("/sessions/revoke-all")
def revoke_my_other_sessions(request: Request, session: FullSession, ctx: Ctx) -> dict[str, Any]:
    """Cierre global: revoca todas las demás sesiones del usuario y conserva la actual."""
    validate_origin(request, ctx)
    with ctx.database.connect() as db:
        count = revoke_sessions_except(db, session.user_id, session.session_id)
        record_event(
            db,
            "auth.session_revoke_all",
            "success",
            actor_user_id=session.user_id,
            ip=client_ip(request),
            details={"revoked": count},
        )
    return {"revoked": count}


@router.post("/reauth")
def reauthenticate(
    request: Request, payload: ReauthRequest, session: CurrentSession, ctx: Ctx
) -> dict[str, Any]:
    """Vuelve a pedir la contraseña antes de una operación sensible. Limitado como el login.
    `def`: Argon2 es CPU."""
    validate_origin(request, ctx)
    key = f"reauth:{session.user_id}"
    if ctx.limiter.is_limited(key):
        raise HTTPException(status_code=429, detail="Demasiados intentos. Inténtalo más tarde.")
    with ctx.database.connect() as db:
        ok = verify_user_password(db, session.user_id, payload.password)
        if ok:
            mark_reauthenticated(db, session.session_id)
        record_event(
            db,
            "auth.reauth",
            "success" if ok else "failure",
            actor_user_id=session.user_id,
            ip=client_ip(request),
        )
    if not ok:
        ctx.limiter.record(key)
        raise HTTPException(status_code=403, detail="La contraseña no es correcta")
    ctx.limiter.clear(key)
    return {"reauthenticated": True, "valid_seconds": ctx.settings.iam_reauth_window_seconds}


@router.get("/security/events")
def my_security_events(session: FullSession, ctx: Ctx, limit: int = 50) -> dict[str, Any]:
    """Historial de seguridad de la propia cuenta: accesos, intentos fallidos, cambios de MFA y
    acciones de administradores sobre ella. Sin detalles internos."""
    with ctx.database.connect() as db:
        events = account_events(db, user_id=session.user_id, email=session.email, limit=limit)
    return {"events": events}


FORGOT_MESSAGE = (
    "Si existe una cuenta con ese correo, recibirás un enlace para restablecer la contraseña. "
    "Caduca en 15 minutos."
)


@router.post("/password/forgot", status_code=202)
def forgot_password(
    request: Request, payload: ForgotPasswordRequest, ctx: Ctx, background: BackgroundTasks
) -> dict[str, Any]:
    """Siempre la misma respuesta y el envío en segundo plano: ni el texto ni el tiempo revelan si
    la cuenta existe. Limitado por IP y por correo."""
    validate_origin(request, ctx)
    ip = client_ip(request)
    ip_key, email_key = f"forgot-ip:{ip}", f"forgot:{payload.email.strip().lower()}"
    if ctx.ip_limiter.is_limited(ip_key):
        raise HTTPException(status_code=429, detail="Demasiadas solicitudes. Inténtalo más tarde.")
    ctx.ip_limiter.record(ip_key)
    if ctx.limiter.is_limited(email_key):
        return {"message": FORGOT_MESSAGE}  # igual que siempre: no se revela el límite por cuenta
    ctx.limiter.record(email_key)
    created = None
    with ctx.database.connect() as db:
        if ctx.mail.enabled:
            created = create_reset_token(
                db, payload.email, ttl_seconds=ctx.settings.iam_recovery_token_ttl
            )
        record_event(
            db,
            "auth.password_reset_request",
            "success" if created else "failure",
            actor_user_id=created[0] if created else None,
            target_id=pseudonymize(payload.email),
            ip=ip,
            details=None if ctx.mail.enabled else {"reason": "mail_disabled"},
        )
    if created is not None:
        _, email, token = created
        base = (ctx.settings.iam_public_base_url or "").rstrip("/")
        minutes = ctx.settings.iam_recovery_token_ttl // 60
        notify(
            ctx.mail,
            background,
            email,
            "Restablecer tu contraseña",
            [
                "Alguien (esperamos que tú) ha pedido restablecer la contraseña de NEXARO.",
                "",
                f"Abre este enlace en los próximos {minutes} minutos (solo sirve una vez):",
                f"{base}/#/reset/{token}",
                "",
                "Restablecer la contraseña no desactiva la verificación en dos pasos.",
                "Si no lo has pedido tú, ignora este correo: tu contraseña no cambia.",
            ],
        )
    return {"message": FORGOT_MESSAGE}


@router.post("/password/reset")
def reset_password(
    request: Request, payload: ResetPasswordRequest, ctx: Ctx, background: BackgroundTasks
) -> dict[str, Any]:
    """Fija la contraseña con el token del correo, lo invalida y cierra todas las sesiones."""
    validate_origin(request, ctx)
    ip = client_ip(request)
    ip_key = f"reset-ip:{ip}"
    if ctx.ip_limiter.is_limited(ip_key):
        raise HTTPException(status_code=429, detail="Demasiados intentos. Inténtalo más tarde.")
    ensure_not_breached(ctx.settings, payload.new_password)
    error: HTTPException | None = None
    user_id = ""
    try:
        with ctx.database.connect() as db:
            user_id = reset_password_with_token(db, payload.token, payload.new_password)
    except ResetTokenError as exc:
        error = HTTPException(status_code=400, detail=str(exc))
    except ValueError as exc:  # política de contraseñas: el token sigue valiendo
        raise HTTPException(status_code=400, detail=str(exc)) from None
    with ctx.database.connect() as db:
        record_event(
            db,
            "auth.password_reset",
            "success" if error is None else "failure",
            actor_user_id=user_id or None,
            ip=ip,
        )
        email = (
            db.execute("SELECT email FROM users WHERE id = ?", (user_id,)).fetchone()
            if user_id
            else None
        )
    if error is not None:
        ctx.ip_limiter.record(ip_key)
        raise error
    if email is not None:
        notify(
            ctx.mail,
            background,
            email["email"],
            "Tu contraseña se ha restablecido",
            ["Se ha restablecido tu contraseña y se han cerrado todas tus sesiones."],
        )
    return {"reset": True}
