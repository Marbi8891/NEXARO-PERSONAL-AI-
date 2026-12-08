"""NEXARO Private Network (ADR-0053): estado de Tailscale para el Control Center.

El backend no habla con Tailscale: corre en un contenedor Linux y Tailscale vive en Windows. Lee la
instantánea que escribe el agente (`scripts/remote_access.ps1 snapshot`, cada minuto) en una
carpeta montada en solo lectura, la valida campo a campo (el archivo viene de fuera del proceso:
nada se pasa tal cual) y calcula los diagnósticos con su propia configuración.

Nada de este módulo cambia la red: activar o retirar Serve lo hace el propietario con el script
(`plan` le da los comandos exactos). Por eso el panel no puede dejar NEXARO inaccesible.
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from nexaro_core.config import Settings

SCHEMA_VERSION = 1
MAX_BYTES = 2 * 1024 * 1024
MAX_PEERS = 200
MAX_OPERATIONS = 50
CONSOLE_URL = "https://login.tailscale.com/admin/machines"
DNS_CONSOLE_URL = "https://login.tailscale.com/admin/dns"
DOWNLOAD_URL = "https://tailscale.com/download/windows"


class SnapshotError(ValueError):
    """La instantánea no tiene la forma esperada."""


# --- Validación (el archivo es una entrada externa) -------------------------------------------


def _text(value: Any, limit: int = 300) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise SnapshotError("se esperaba texto")
    return value[:limit]


def _flag(value: Any) -> bool:
    if not isinstance(value, bool):
        raise SnapshotError("se esperaba verdadero o falso")
    return value


def _number(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise SnapshotError("se esperaba un número")
    return float(value)


def _texts(value: Any, limit: int = 50) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise SnapshotError("se esperaba una lista")
    return [t for t in (_text(v, 200) for v in value[:limit]) if t]


def _obj(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise SnapshotError("se esperaba un objeto")
    return value


def _http(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    v = _obj(value)
    status = _number(v.get("status"))
    return {
        "url": _text(v.get("url")),
        "ok": _flag(v.get("ok")),
        "status": int(status) if status is not None else None,
        "ms": _number(v.get("ms")),
        "error": _text(v.get("error")),
    }


def _device(value: Any) -> dict[str, Any]:
    v = _obj(value)
    host = _text(v.get("name"), 100) or ""
    dns_name = _text(v.get("dns_name"), 253) or ""
    return {
        # El nombre de la tailnet (MagicDNS), el que muestran `tailscale status` y la consola. El
        # HostName del sistema puede ser otro (en Windows en mayúsculas, en Android el modelo).
        "name": dns_name.split(".")[0] or host,
        "host": host,
        "dns_name": dns_name,
        "ips": _texts(v.get("ips"), 8),
        "os": _text(v.get("os"), 40) or "",
        "online": _flag(v.get("online")),
        "last_seen": _text(v.get("last_seen"), 40),
        "is_self": _flag(v.get("is_self")),
        "exit_node": _flag(v.get("exit_node")),
        "tags": _texts(v.get("tags"), 20),
    }


def validate(raw: Any) -> dict[str, Any]:
    """Devuelve solo los campos conocidos, con su tipo comprobado."""
    data = _obj(raw)
    if data.get("schema") != SCHEMA_VERSION:
        raise SnapshotError(f"versión de esquema no admitida: {data.get('schema')!r}")
    generated = _text(data.get("generated_at"), 40)
    try:
        generated_ts = datetime.fromisoformat(str(generated).replace("Z", "+00:00")).timestamp()
    except ValueError as exc:
        raise SnapshotError("fecha de la instantánea no válida") from exc
    agent = _obj(data.get("agent"))
    nexaro = _obj(data.get("nexaro"))
    port = _number(nexaro.get("port"))
    if port is None or not 1 <= port <= 65535:
        raise SnapshotError("puerto de NEXARO no válido")
    ts = _obj(data.get("tailscale"))
    serve = _obj(data.get("serve"))
    checks = _obj(data.get("checks"))
    dns = checks.get("dns")
    peers_raw = ts.get("peers") or []
    if not isinstance(peers_raw, list):
        raise SnapshotError("lista de dispositivos no válida")
    targets = []
    for item in (serve.get("targets") or [])[:50]:
        t = _obj(item)
        targets.append(
            {
                "host": _text(t.get("host"), 300) or "",
                "path": _text(t.get("path"), 300) or "",
                "proxy": _text(t.get("proxy"), 300) or "",
            }
        )
    return {
        "generated_at": generated,
        "generated_ts": generated_ts,
        "agent": {
            "host": _text(agent.get("host"), 100),
            "interval_minutes": _number(agent.get("interval_minutes")),
        },
        "nexaro": {
            "port": int(port),
            "port_source": _text(nexaro.get("port_source"), 40),
            "backend_ports": _texts(nexaro.get("backend_ports"), 10),
            "backend_loopback_only": _flag(nexaro.get("backend_loopback_only")),
            "health": _http(nexaro.get("health")),
            "controller_ports": _texts(nexaro.get("controller_ports"), 10),
        },
        "ollama": [
            {
                "name": _text(_obj(o).get("name"), 100) or "",
                "published": _flag(_obj(o).get("published")),
                "ports": _text(_obj(o).get("ports"), 300) or "",
            }
            for o in (data.get("ollama") or [])[:10]
        ],
        "docker": {
            "available": _flag(_obj(data.get("docker") or {"available": False})["available"])
        },
        "tailscale": {
            "installed": _flag(ts.get("installed")),
            "version": _text(ts.get("version"), 60),
            "backend_state": _text(ts.get("backend_state"), 40),
            "magic_dns_suffix": _text(ts.get("magic_dns_suffix"), 253),
            "cert_domains": _texts(ts.get("cert_domains"), 20),
            "health": _texts(ts.get("health"), 20),
            "self": _device(ts["self"]) if ts.get("self") else None,
            "peers": [_device(p) for p in peers_raw[:MAX_PEERS]],
            "peers_truncated": bool(ts.get("peers_truncated")) or len(peers_raw) > MAX_PEERS,
        },
        "serve": {
            "available": _flag(serve.get("available")),
            "targets": targets,
            "funnel_hosts": _texts(serve.get("funnel_hosts"), 20),
        },
        "checks": {
            "dns": None
            if dns is None
            else {
                "name": _text(_obj(dns).get("name"), 253),
                "resolved": _flag(_obj(dns).get("resolved")),
                "addresses": _texts(_obj(dns).get("addresses"), 8),
                "error": _text(_obj(dns).get("error")),
            },
            "https": _http(checks.get("https")),
        },
    }


def load(path: str, stale_seconds: int, now: float | None = None) -> dict[str, Any]:
    """Estado del agente: disabled, no_data, invalid, stale u ok (con `data` validado)."""
    now = time.time() if now is None else now
    if not path:
        return {"state": "disabled", "data": None, "error": None, "age_seconds": None}
    file = Path(path)
    try:
        size = file.stat().st_size
    except FileNotFoundError:
        return {"state": "no_data", "data": None, "error": None, "age_seconds": None}
    except OSError as exc:
        return {
            "state": "invalid",
            "data": None,
            "error": f"No se puede leer: {exc.strerror}",
            "age_seconds": None,
        }
    if size > MAX_BYTES:
        return {
            "state": "invalid",
            "data": None,
            "error": "La instantánea es demasiado grande",
            "age_seconds": None,
        }
    try:
        data = validate(json.loads(file.read_text(encoding="utf-8-sig")))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {
            "state": "invalid",
            "data": None,
            "error": f"No es JSON válido: {type(exc).__name__}",
            "age_seconds": None,
        }
    except SnapshotError as exc:
        return {"state": "invalid", "data": None, "error": str(exc), "age_seconds": None}
    age = max(0.0, now - data["generated_ts"])
    state = "stale" if age > stale_seconds else "ok"
    return {"state": state, "data": data, "error": None, "age_seconds": round(age)}


def operations(path: str, limit: int = MAX_OPERATIONS) -> list[dict[str, Any]]:
    """Últimas operaciones del script (operations.jsonl), las más recientes primero."""
    if not path:
        return []
    file = Path(path).with_name("operations.jsonl")
    try:
        with file.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            handle.seek(max(0, handle.tell() - 64 * 1024))
            lines = handle.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return []
    result = []
    for line in reversed(lines):
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(item, dict):
            continue
        result.append(
            {
                "ts": str(item.get("ts", ""))[:40],
                "action": str(item.get("action", ""))[:40],
                "result": str(item.get("result", ""))[:20],
                "detail": str(item.get("detail", ""))[:300],
            }
        )
        if len(result) >= limit:
            break
    return result


# --- Interpretación ---------------------------------------------------------------------------


def _local_targets(data: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Destinos de Serve: los que van a NEXARO y los que van a otra parte."""
    port = data["nexaro"]["port"]
    ours = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}
    mine: list[dict[str, Any]] = []
    other: list[dict[str, Any]] = []
    for t in data["serve"]["targets"]:
        (mine if t["proxy"].rstrip("/") in ours else other).append(t)
    return mine, other


def private_url(data: dict[str, Any]) -> str | None:
    me = data["tailscale"]["self"]
    mine, _ = _local_targets(data)
    if not me or not me["dns_name"] or not mine:
        return None
    return f"https://{me['dns_name']}"


def devices(data: dict[str, Any], known: frozenset[str]) -> list[dict[str, Any]]:
    ts = data["tailscale"]
    nodes = ([ts["self"]] if ts["self"] else []) + ts["peers"]

    def is_known(d: dict[str, Any]) -> bool | None:
        return (d["name"].lower() in known or d["host"].lower() in known) if known else None

    return [
        {**d, "known": is_known(d)}
        for d in sorted(nodes, key=lambda d: (not d["is_self"], not d["online"], d["name"].lower()))
    ]


def _diag(key: str, label: str, status: str, detail: str) -> dict[str, str]:
    return {"key": key, "label": label, "status": status, "detail": detail}


def diagnostics(snapshot: dict[str, Any], settings: Settings) -> list[dict[str, str]]:
    """Cada comprobación: ok, info, warning, critical o unknown (sin datos para saberlo)."""
    state, data = snapshot["state"], snapshot["data"]
    result = []
    agent_text = {
        "disabled": ("unknown", "Módulo desactivado (NETWORK_STATUS_PATH vacío)."),
        "no_data": (
            "warning",
            "El agente de Windows aún no ha escrito ningún estado: "
            "programa la tarea (install-task).",
        ),
        "invalid": ("critical", f"La instantánea no es válida: {snapshot['error']}."),
        "stale": (
            "warning",
            f"El último estado tiene {snapshot['age_seconds']} s: "
            "la tarea programada no se está ejecutando.",
        ),
        "ok": (
            "ok",
            f"Estado de hace {snapshot['age_seconds']} s, "
            f"desde {data['agent']['host'] if data else '?'}.",
        ),
    }[state]
    result.append(_diag("agent", "Agente de Windows", *agent_text))
    if data is None:
        return result
    ts, nexaro = data["tailscale"], data["nexaro"]
    me = ts["self"]
    running = ts["backend_state"] == "Running"
    mine, other = _local_targets(data)
    url = private_url(data)

    health = nexaro["health"]
    result.append(
        _diag(
            "backend_local",
            "NEXARO en local",
            "ok" if health and health["ok"] else "critical",
            f"127.0.0.1:{nexaro['port']} responde en {health['ms']:.0f} ms (visto desde Windows)."
            if health and health["ok"]
            else f"127.0.0.1:{nexaro['port']} no responde desde Windows: "
            f"{(health or {}).get('error') or 'sin respuesta'}.",
        )
    )
    if not nexaro["backend_ports"]:
        result.append(
            _diag(
                "backend_bind",
                "Publicación del backend",
                "warning",
                f"{nexaro['port_source']}: Docker no informa de puertos publicados.",
            )
        )
    else:
        result.append(
            _diag(
                "backend_bind",
                "Publicación del backend",
                "ok" if nexaro["backend_loopback_only"] else "critical",
                "Solo en 127.0.0.1: " + "; ".join(nexaro["backend_ports"])
                if nexaro["backend_loopback_only"]
                else "Publicado en todas las interfaces: " + "; ".join(nexaro["backend_ports"]),
            )
        )
    exposed = [o for o in data["ollama"] if o["published"]]
    result.append(
        _diag(
            "ollama_private",
            "Ollama sin exponer",
            "critical" if exposed else "ok",
            "Publica puertos en el host: "
            + "; ".join(f"{o['name']} ({o['ports']})" for o in exposed)
            if exposed
            else "Ningún contenedor de Ollama publica puertos.",
        )
    )
    result.append(
        _diag(
            "docker",
            "Docker",
            "ok" if data["docker"]["available"] else "warning",
            "El agente consulta Docker."
            if data["docker"]["available"]
            else "El agente no encuentra el cliente de Docker.",
        )
    )
    if not ts["installed"]:
        result.append(
            _diag("tailscale", "Tailscale", "warning", "No está instalado en este equipo.")
        )
        return result
    result.append(
        _diag(
            "tailscale",
            "Tailscale",
            "ok" if running else "warning",
            f"Conectado ({ts['version'] or 'versión desconocida'})."
            if running
            else f"Estado: {ts['backend_state'] or 'no responde'}. "
            "Inicia sesión en la app de Tailscale.",
        )
    )
    if ts["health"]:
        result.append(
            _diag("tailscale_health", "Avisos de Tailscale", "warning", " ".join(ts["health"]))
        )
    if not running:
        return result
    certs = me is not None and me["dns_name"] in ts["cert_domains"]
    result.append(
        _diag(
            "certificates",
            "Certificados HTTPS",
            "ok" if certs else "warning",
            f"Tailscale emite certificado para {me['dns_name']}."
            if certs and me
            else "Activa MagicDNS y HTTPS Certificates en la consola de Tailscale.",
        )
    )
    funnel = data["serve"]["funnel_hosts"]
    result.append(
        _diag(
            "funnel",
            "Funnel desactivado",
            "critical" if funnel else "ok",
            "Funnel publica en Internet: "
            + ", ".join(funnel)
            + ". Desactívalo: tailscale funnel reset."
            if funnel
            else "Nada se publica en Internet.",
        )
    )
    if other:
        result.append(
            _diag(
                "serve",
                "Tailscale Serve",
                "critical",
                "Serve publica otro destino: "
                + ", ".join(t["proxy"] for t in other)
                + f". NEXARO está en 127.0.0.1:{nexaro['port']}.",
            )
        )
    elif mine:
        result.append(
            _diag(
                "serve",
                "Tailscale Serve",
                "ok",
                f"Publica 127.0.0.1:{nexaro['port']} solo en la tailnet: {url}.",
            )
        )
    else:
        result.append(
            _diag(
                "serve",
                "Tailscale Serve",
                "info",
                "No publica NEXARO: acceso solo local (plan de activación).",
            )
        )
    dns = data["checks"]["dns"]
    if dns is not None:
        result.append(
            _diag(
                "dns",
                "Resolución DNS",
                "ok" if dns["resolved"] else "warning",
                f"{dns['name']} resuelve a {', '.join(dns['addresses'])}."
                if dns["resolved"]
                else f"{dns['name']} no resuelve en Windows: {dns['error'] or 'sin respuesta'}.",
            )
        )
    https = data["checks"]["https"]
    if mine and https is not None:
        result.append(
            _diag(
                "https",
                "Acceso por la URL privada",
                "ok" if https["ok"] else "critical",
                f"{https['url']} responde en {https['ms']:.0f} ms."
                if https["ok"]
                else f"{https['url']} no responde: {https['error'] or https['status']}.",
            )
        )
    if mine and url:
        origin_ok = url in settings.allowed_origins
        result.append(
            _diag(
                "origins",
                "Origen permitido",
                "ok" if origin_ok else "warning",
                f"ALLOWED_ORIGINS incluye {url}."
                if origin_ok
                else f"Falta {url} en ALLOWED_ORIGINS: el login remoto dará 403.",
            )
        )
        result.append(
            _diag(
                "cookies",
                "Cookies seguras",
                "ok" if settings.cookie_secure else "warning",
                "COOKIE_SECURE=true."
                if settings.cookie_secure
                else "COOKIE_SECURE no es true: la cookie de sesión podría viajar sin HTTPS.",
            )
        )
    known = settings.network_known_devices
    found = devices(data, known)
    if not known:
        result.append(
            _diag(
                "devices",
                "Dispositivos reconocidos",
                "info",
                "Define NETWORK_KNOWN_DEVICES para marcar los que no reconozcas.",
            )
        )
    else:
        unknown = [d["name"] for d in found if d["known"] is False]
        result.append(
            _diag(
                "devices",
                "Dispositivos reconocidos",
                "warning" if unknown else "ok",
                "No reconocidos: " + ", ".join(unknown) + ". Revísalos en la consola de Tailscale."
                if unknown
                else f"Los {len(found)} dispositivos están en tu lista.",
            )
        )
    return result


def services(data: dict[str, Any] | None, settings: Settings) -> list[dict[str, Any]]:
    """Servicios de NEXARO y cómo se llega a cada uno. Lo que no se puede comprobar se dice."""
    if data is None:
        return []
    port = data["nexaro"]["port"]
    url = private_url(data)
    health = data["nexaro"]["health"] or {}
    exposure = "Tailnet (Serve) y local" if url else "Solo local"
    result = [
        {
            "name": "NEXARO (API e interfaz)",
            "local": f"http://127.0.0.1:{port}",
            "private": url,
            "exposure": exposure,
            "status": "ok" if health.get("ok") else "down",
            "detail": "Sesión de NEXARO obligatoria; Tailscale es una capa más, no la sustituye.",
        },
        {
            "name": "Control Center",
            "local": f"http://127.0.0.1:{port}/#/control",
            "private": f"{url}/#/control" if url else None,
            "exposure": exposure,
            "status": "ok" if health.get("ok") else "down",
            "detail": "Solo administradores: el servidor lo comprueba en cada petición.",
        },
    ]
    controller = data["nexaro"]["controller_ports"]
    result.append(
        {
            "name": "Página de recuperación (controller)",
            "local": "http://" + controller[0].split("-> ")[-1] if controller else None,
            "private": None,
            "exposure": "Solo local" if controller else "No activa",
            "status": "ok"
            if controller and all("127.0.0.1" in p for p in controller)
            else ("critical" if controller else "disabled"),
            "detail": "Independiente de Tailscale: arranca NEXARO aunque la red privada falle.",
        }
    )
    for o in data["ollama"]:
        result.append(
            {
                "name": f"Ollama ({o['name']})",
                "local": None,
                "private": None,
                "exposure": f"Publicado: {o['ports']}"
                if o["published"]
                else "Solo red interna de Docker",
                "status": "critical" if o["published"] else "ok",
                "detail": "No debe publicarse nunca: el backend lo usa por la red interna.",
            }
        )
    result.append(
        {
            "name": "Docker",
            "local": None,
            "private": None,
            "exposure": "Sin red",
            "status": "ok" if data["docker"]["available"] else "unknown",
            "detail": "Solo el contenedor controller usa el socket de Docker (ADR-0052).",
        }
    )
    result.append(
        {
            "name": "Base de datos (SQLite)",
            "local": None,
            "private": None,
            "exposure": "Sin red",
            "status": "ok",
            "detail": "Archivo en un volumen de Docker; solo el backend lo abre.",
        }
    )
    return result


def plan(snapshot: dict[str, Any], settings: Settings) -> list[dict[str, Any]]:
    """Pasos para activar el acceso privado, marcando los ya hechos. Nada se ejecuta desde aquí."""
    data = snapshot["data"]
    ts = data["tailscale"] if data else None
    running = bool(ts and ts["backend_state"] == "Running")
    me = ts["self"] if ts else None
    mine = _local_targets(data)[0] if data else []
    port = data["nexaro"]["port"] if data else None
    url = (
        f"https://{me['dns_name']}"
        if me and me["dns_name"]
        else "https://<equipo>.<tailnet>.ts.net"
    )
    local = f"http://127.0.0.1:{port}" if port else "http://127.0.0.1:<puerto>"
    script = r"pwsh -File .\scripts\remote_access.ps1"
    origins = f"ALLOWED_ORIGINS={url},{local},{local.replace('127.0.0.1', 'localhost')}"

    def step(
        title: str,
        done: bool | None,
        *,
        command: str | None = None,
        link: str | None = None,
        note: str = "",
        manual: bool = True,
    ) -> dict[str, Any]:
        return {
            "title": title,
            "done": done,
            "command": command,
            "link": link,
            "note": note,
            "manual": manual,
        }

    return [
        step(
            "Programar el agente de estado (cada minuto)",
            snapshot["state"] in ("ok", "stale"),
            command=f"{script} install-task -Apply",
            note="Desde la carpeta del repositorio. Sin -Apply solo muestra lo que haría.",
        ),
        step(
            "Instalar Tailscale en Windows e iniciar sesión",
            (ts["installed"] and running) if ts else None,
            link=DOWNLOAD_URL,
        ),
        step(
            "Instalar Tailscale en Android con la misma cuenta",
            None,
            note="Google Play. Opcional: también en el MacBook.",
        ),
        step(
            "Activar MagicDNS y HTTPS Certificates",
            (me is not None and me["dns_name"] in ts["cert_domains"]) if ts and running else None,
            link=DNS_CONSOLE_URL,
        ),
        step(
            "Publicar NEXARO solo en la tailnet (Serve, nunca Funnel)",
            bool(mine) if data else None,
            command=f"{script} enable -Apply",
            note=f"Comprueba antes que el puerto es el de nexaro-backend ({local}) y que responde.",
        ),
        step(
            "Permitir la URL privada en .env",
            (url in settings.allowed_origins and settings.cookie_secure) if mine else None,
            command=f"{origins}\nCOOKIE_SECURE=true",
            note="En .env (no se versiona). Después recrea el backend: "
            "docker compose up -d --build --no-deps backend",
        ),
        step(
            "Comprobar",
            None,
            command=f"{script} check",
            note="Debe terminar en «Sin problemas bloqueantes».",
        ),
    ]


def findings(snapshot: dict[str, Any], settings: Settings) -> list[tuple[str, str | None, str]]:
    """(regla, severidad o None, mensaje) para el monitor. Sin datos frescos, solo el agente."""
    state, data = snapshot["state"], snapshot["data"]
    if state == "disabled":
        return []
    result: list[tuple[str, str | None, str]] = [
        (
            "network_agent",
            {"stale": "warning", "invalid": "warning"}.get(state),
            "Red privada: el agente de Windows no actualiza el estado"
            if state == "stale"
            else f"Red privada: instantánea no válida ({snapshot['error']})"
            if state == "invalid"
            else "Red privada: agente al día",
        )
    ]
    if state != "ok" or data is None:
        return result
    mine, other = _local_targets(data)
    funnel = data["serve"]["funnel_hosts"]
    exposed = [o["name"] for o in data["ollama"] if o["published"]]
    https = data["checks"]["https"]
    known = settings.network_known_devices
    unknown = [d["name"] for d in devices(data, known) if d["known"] is False]
    result += [
        (
            "network_funnel",
            "critical" if funnel else None,
            "Tailscale Funnel publica en Internet: " + ", ".join(funnel),
        ),
        (
            "network_serve_target",
            "critical" if other else None,
            "Tailscale Serve publica otro destino: " + ", ".join(t["proxy"] for t in other),
        ),
        (
            "network_ollama_exposed",
            "critical" if exposed else None,
            "Ollama publica puertos en el host: " + ", ".join(exposed),
        ),
        (
            "network_https",
            "warning" if mine and https is not None and not https["ok"] else None,
            "La URL privada de NEXARO no responde",
        ),
        (
            "network_unknown_device",
            "warning" if unknown else None,
            "Dispositivos no reconocidos en la tailnet: " + ", ".join(unknown),
        ),
    ]
    return result


def report(settings: Settings, now: float | None = None) -> dict[str, Any]:
    snapshot = load(settings.network_status_path, settings.network_stale_seconds, now)
    data = snapshot["data"]
    overview: dict[str, Any] | None = None
    found: list[dict[str, Any]] = []
    if data is not None:
        ts = data["tailscale"]
        me = ts["self"]
        found = devices(data, settings.network_known_devices)
        mine, other = _local_targets(data)
        https = data["checks"]["https"]
        overview = {
            "tailscale": "not_installed"
            if not ts["installed"]
            else (ts["backend_state"] or "unknown"),
            "version": ts["version"],
            "serve": "funnel"
            if data["serve"]["funnel_hosts"]
            else ("other" if other else ("active" if mine else "off")),
            "node": me["name"] if me else None,
            "dns_name": me["dns_name"] if me else None,
            "ips": me["ips"] if me else [],
            "private_url": private_url(data),
            "local_url": f"http://127.0.0.1:{data['nexaro']['port']}",
            "port_source": data["nexaro"]["port_source"],
            "devices": len(found),
            "online": sum(1 for d in found if d["online"]),
            "connectivity": None if https is None else https["ok"],
            "certificates": ts["cert_domains"],
            "generated_at": data["generated_at"],
            "agent_host": data["agent"]["host"],
        }
    return {
        "state": snapshot["state"],
        "error": snapshot["error"],
        "age_seconds": snapshot["age_seconds"],
        "stale_after_seconds": settings.network_stale_seconds,
        "checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "overview": overview,
        "devices": found,
        "peers_truncated": bool(data and data["tailscale"]["peers_truncated"]),
        "known_devices_configured": bool(settings.network_known_devices),
        "services": services(data, settings),
        "diagnostics": diagnostics(snapshot, settings),
        "operations": operations(settings.network_status_path),
        "console_url": CONSOLE_URL,
    }
