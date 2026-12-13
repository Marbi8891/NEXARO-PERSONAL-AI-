"""Recuperación de último recurso desde el servidor (ADR-0056).

Para cuando no hay otra vía: el único administrador perdió el móvil y los códigos, o no hay
correo configurado para restablecer la contraseña. Exige acceso a la consola del servidor (la
verificación reforzada es tener el equipo), confirmar la ruta de la base y escribir un motivo.
Hace una copia antes, cierra todas las sesiones de la cuenta y deja constancia en la auditoría.

    docker compose exec backend python -m nexaro_api.iam_recovery \\
        --confirm-database /data/nexaro.db --email tu@correo --reset-mfa [--reset-password]
"""

import argparse
import getpass
from pathlib import Path

from nexaro_api.bootstrap import migrate
from nexaro_api.bootstrap_admin import create_backup
from nexaro_core.audit import record_event
from nexaro_core.config import get_settings
from nexaro_core.database import Database
from nexaro_core.identity import set_password
from nexaro_core.identity.admin_iam import admin_reset_mfa


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Recuperación de una cuenta desde el servidor.")
    parser.add_argument("--confirm-database", required=True, help="Ruta exacta de DATABASE_PATH.")
    parser.add_argument("--email", required=True)
    parser.add_argument("--reset-mfa", action="store_true", help="Quita TOTP, passkeys y códigos.")
    parser.add_argument("--reset-password", action="store_true", help="Pide una contraseña nueva.")
    args = parser.parse_args(argv)

    if not (args.reset_mfa or args.reset_password):
        raise SystemExit("Indica --reset-mfa, --reset-password o ambos. No se ha modificado nada.")
    database_path = get_settings().database_path.expanduser().resolve()
    if Path(args.confirm_database).expanduser().resolve() != database_path:
        raise SystemExit(
            "La ruta confirmada no coincide con DATABASE_PATH. No se ha modificado nada."
        )
    if not database_path.is_file():
        raise SystemExit("No existe la base de datos. No se ha modificado nada.")

    database = Database(database_path)
    migrate(database)
    with database.connect() as db:
        row = db.execute(
            "SELECT id, email FROM users WHERE email = ? COLLATE NOCASE", (args.email.strip(),)
        ).fetchone()
    if row is None:
        raise SystemExit("No existe esa cuenta. No se ha modificado nada.")

    reason = input("Motivo (queda en la auditoría): ").strip()
    if len(reason) < 10:
        raise SystemExit("Explica el motivo (al menos 10 caracteres). No se ha modificado nada.")
    new_password = None
    if args.reset_password:
        new_password = getpass.getpass("Contraseña nueva (mínimo 12 caracteres): ")
        if new_password != getpass.getpass("Repite la contraseña: "):
            raise SystemExit("Las contraseñas no coinciden. No se ha modificado nada.")

    print("Copia de seguridad creada:", create_backup(database_path))
    try:
        with database.connect() as db:
            result = admin_reset_mfa(db, row["id"]) if args.reset_mfa else {}
            if new_password is not None:
                set_password(db, row["id"], new_password)
                db.execute(
                    "UPDATE sessions SET revoked_at = CURRENT_TIMESTAMP "
                    "WHERE user_id = ? AND revoked_at IS NULL",
                    (row["id"],),
                )
            record_event(
                db,
                "admin.cli_recovery",
                "success",
                target_type="user",
                target_id=row["id"],
                details={
                    **result,
                    "password_reset": new_password is not None,
                    "reason": reason,
                },
            )
    except ValueError as exc:  # política de contraseñas: nada se ha aplicado
        raise SystemExit(f"{exc}. No se ha modificado nada.") from None
    print(
        f"Hecho. {row['email']}: sesiones cerradas.",
        "Vuelve a activar el MFA al entrar." if args.reset_mfa else "",
    )


if __name__ == "__main__":
    main()
