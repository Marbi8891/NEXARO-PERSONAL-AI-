"""Stack Docker (ADR-0021): Ollama opcional por perfil, sin puertos, con modelos persistentes, y
scripts de arranque y smoke sin operaciones destructivas.

Los tests con `docker compose config` solo necesitan la CLI de Docker (no el daemon) y se omiten
si no está. El funcionamiento real (contenedores, Ollama y el modelo) lo prueba `make smoke`.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = (ROOT / "compose.yaml").read_text(encoding="utf-8")
BACKEND = COMPOSE.split("\n  backend:\n", 1)[1].split("\n  executor:\n", 1)[0]
EXECUTOR = COMPOSE.split("\n  executor:\n", 1)[1].split("\n  controller:\n", 1)[0]
CONTROLLER = COMPOSE.split("\n  controller:\n", 1)[1].split("\n  ollama:\n", 1)[0]
OLLAMA = COMPOSE.split("\n  ollama:\n", 1)[1].split("\nvolumes:\n", 1)[0]
STACK = ROOT / "scripts" / "stack.sh"
MAKEFILE = (ROOT / "Makefile").read_text(encoding="utf-8")
DOCKERFILE = (ROOT / "Dockerfile").read_text(encoding="utf-8")

# En Windows, Git Bash va antes que `shutil.which`: System32\bash.exe es el lanzador de WSL.
_GIT_BASH = (r"C:\Program Files\Git\bin\bash.exe", r"C:\Program Files\Git\usr\bin\bash.exe")


def _find_bash() -> str | None:
    if os.name == "nt":
        for candidate in _GIT_BASH:
            if Path(candidate).is_file():
                return candidate
    found = shutil.which("bash")
    if found:
        return found
    if os.name != "nt" and Path("/bin/bash").is_file():
        return "/bin/bash"
    return None


BASH = _find_bash()
needs_bash = pytest.mark.skipif(BASH is None, reason="sin bash")


def test_project_name_is_fixed_so_the_data_volume_never_changes() -> None:
    assert re.search(r"^name: nexaro-personal-ai$", COMPOSE, re.MULTILINE)


def test_ollama_is_optional_and_never_published() -> None:
    assert 'profiles: ["ollama"]' in OLLAMA
    assert "ports:" not in OLLAMA and "11434:" not in OLLAMA
    assert re.search(r"aliases:\s+- ollama", OLLAMA)  # misma URL que el Ollama externo


def test_executor_is_opt_in_isolated_and_never_sees_the_data_volume() -> None:
    # APEX M3, opción B (docs/security/AGENT_EXECUTOR.md).
    assert 'profiles: ["agents"]' in EXECUTOR
    assert "network_mode: none" in EXECUTOR and "ports:" not in EXECUTOR
    assert 'user: "10002:10001"' in EXECUTOR
    assert "read_only: true" in EXECUTOR and "- ALL" in EXECUTOR
    assert "no-new-privileges:true" in EXECUTOR and "pids_limit:" in EXECUTOR
    assert "mem_limit:" in EXECUTOR
    assert "/data" not in EXECUTOR and "nexaro_data" not in EXECUTOR
    assert "- nexaro_workspaces:/workspaces" in EXECUTOR
    assert "- nexaro_executor:/run/nexaro-executor" in EXECUTOR
    assert 'EXECUTOR_PEER_UID: "10001"' in EXECUTOR
    # El backend comparte los workspaces y el socket, y la ejecución sigue apagada por defecto.
    assert "- nexaro_workspaces:/workspaces" in BACKEND
    assert 'AGENT_EXECUTION_ENABLED: "${AGENT_EXECUTION_ENABLED:-false}"' in BACKEND
    assert "useradd --uid 10002 --gid nexaro" in DOCKERFILE
    assert "chmod 0710 /workspaces" in DOCKERFILE


def test_controller_is_opt_in_and_the_only_service_with_docker_access() -> None:
    # Control Center (ADR-0052): el socket de Docker solo lo ve el controller, nunca el backend.
    assert 'profiles: ["control"]' in CONTROLLER
    assert "- /var/run/docker.sock:/var/run/docker.sock" in CONTROLLER
    assert COMPOSE.count("/var/run/docker.sock:/var/run/docker.sock") == 1
    assert "docker.sock" not in BACKEND and "docker.sock" not in EXECUTOR
    assert len(re.findall(r"docker\.sock", COMPOSE)) == 2  # el montaje, origen y destino
    # Sin datos, sin configuración y sin workspaces; las copias, en solo lectura.
    assert "nexaro_data" not in CONTROLLER and "/workspaces" not in CONTROLLER
    assert ":/backups:ro" in CONTROLLER
    assert 'user: "0:10001"' in CONTROLLER
    for required in ("read_only: true", "- ALL", "no-new-privileges:true", "pids_limit:"):
        assert required in CONTROLLER, required
    assert "mem_limit:" in CONTROLLER and "healthcheck:" in CONTROLLER
    # La página de recuperación solo escucha en localhost.
    assert '- "127.0.0.1:${CONTROLLER_PORT:-8003}:8003"' in CONTROLLER
    # Nunca se gestiona a sí mismo y el backend lo usa solo si se configura.
    assert 'CONTROLLER_SELF: "nexaro-controller"' in CONTROLLER
    assert 'CONTROLLER_SOCKET: "${CONTROLLER_SOCKET:-}"' in BACKEND
    assert "- nexaro_controller:/run/nexaro-controller" in BACKEND
    assert "chown 0:10001 /run/nexaro-controller /state" in DOCKERFILE
    assert "chmod 0700 /state" in DOCKERFILE


def test_ollama_has_a_real_healthcheck_and_persistent_models() -> None:
    assert 'test: ["CMD", "ollama", "list"]' in OLLAMA  # consulta la API del servidor
    assert "start_period:" in OLLAMA
    assert "- ollama_models:/root/.ollama" in OLLAMA
    assert re.search(
        r"^volumes:\n  nexaro_data:\n  nexaro_workspaces:\n  nexaro_executor:\n"
        r"  nexaro_controller:\n  nexaro_controller_state:\n  ollama_models:$",
        COMPOSE,
        re.MULTILINE,
    )
    assert "restart: unless-stopped" in OLLAMA


def test_ollama_runs_hardened() -> None:
    for required in ("- ALL", "no-new-privileges:true", "pids_limit:", "mem_limit:", "max-size:"):
        assert required in OLLAMA, required


def test_backend_waits_for_bundled_ollama_only_when_the_profile_is_active() -> None:
    depends = BACKEND.split("depends_on:", 1)[1].split("read_only:", 1)[0]
    assert "condition: service_healthy" in depends
    assert "required: false" in depends  # sin el perfil, el backend arranca solo


def test_network_and_model_are_configurable_with_the_current_defaults() -> None:
    assert 'name: "${OLLAMA_NETWORK:-ollama-local_default}"' in COMPOSE
    assert 'OLLAMA_MODEL: "${OLLAMA_MODEL:-qwen2.5:3b}"' in BACKEND
    assert 'OLLAMA_BASE_URL: "http://ollama:11434"' in BACKEND


def test_data_directory_belongs_to_the_app_user_before_dropping_root() -> None:
    lines = DOCKERFILE.splitlines()
    chown = next(i for i, line in enumerate(lines) if "chown 10001:10001 /data" in line)
    user = next(i for i, line in enumerate(lines) if line.startswith("USER "))
    assert chown < user


def test_make_targets_exist_and_nothing_destroys_volumes() -> None:
    for target in ("up:", "down:", "model:", "model-check:", "smoke:"):
        assert re.search(rf"^{target}", MAKEFILE, re.MULTILINE), target
    assert "scripts/stack.sh preflight" in MAKEFILE and "--wait" in MAKEFILE
    script = STACK.read_text(encoding="utf-8")
    for source in (MAKEFILE, script):
        # Solo código: los comentarios advierten precisamente de «nunca down -v».
        text = "\n".join(ln for ln in source.splitlines() if not ln.lstrip().startswith("#"))
        assert not re.search(r"down\s+(-\w*v|--volumes)", text)
        assert not re.search(r"volume\s+(rm|prune)|system\s+prune|rm\s+-rf", text)


@needs_bash
def test_stack_script_is_valid_bash_3_2_without_newer_features() -> None:
    assert BASH is not None
    script = STACK.read_text(encoding="utf-8")
    result = subprocess.run([BASH, "-n", str(STACK)], capture_output=True, check=False)  # noqa: S603
    assert result.returncode == 0, result.stderr
    # macOS trae bash 3.2: nada de arrays asociativos, mapfile, ${x,,} ni |&.
    for pattern in (r"declare -A", r"\bmapfile\b", r"\breadarray\b", r"\$\{\w+,,\}", r"\|&"):
        assert not re.search(pattern, script), pattern
    # Con pipefail, `| grep -q` da falsos negativos por SIGPIPE: se evita a propósito.
    assert "| grep -q" not in script


@needs_bash
def test_stack_script_rejects_unknown_commands() -> None:
    assert BASH is not None
    result = subprocess.run(  # noqa: S603
        [BASH, str(STACK), "otra"], capture_output=True, text=True, check=False
    )
    assert result.returncode == 2 and "uso:" in result.stderr


def _compose(*args: str, **env: str) -> subprocess.CompletedProcess[str]:
    docker = shutil.which("docker")
    if docker is None:
        pytest.skip("sin la CLI de Docker")
    probe = subprocess.run([docker, "compose", "version"], capture_output=True, check=False)  # noqa: S603
    if probe.returncode != 0:
        pytest.skip("sin docker compose")
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("COMPOSE_", "OLLAMA_"))}
    return subprocess.run(  # noqa: S603
        # --env-file vacío: el .env local (p. ej. con COMPOSE_PROFILES) no altera el resultado.
        [docker, "compose", "--env-file", os.devnull, "-f", str(ROOT / "compose.yaml"), *args],
        capture_output=True,
        text=True,
        check=False,
        env={**clean, **env},
        cwd=ROOT,
    )


def test_compose_config_default_mode_runs_only_the_backend() -> None:
    result = _compose("config", "--services")
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == ["backend"]


def test_compose_config_bundled_mode_adds_ollama_on_its_own_network() -> None:
    result = _compose("config", COMPOSE_PROFILES="ollama", OLLAMA_NETWORK="nexaro_ollama")
    assert result.returncode == 0, result.stderr
    assert "container_name: nexaro-ollama" in result.stdout
    assert "name: nexaro_ollama" in result.stdout
    assert result.stdout.count("published:") == 1  # solo 127.0.0.1:8001 del backend
    assert "host_ip: 127.0.0.1" in result.stdout
    services = _compose("config", "--services", COMPOSE_PROFILES="ollama").stdout.split()
    assert sorted(services) == ["backend", "ollama"]


def test_ai_tuning_variables_from_env_reach_the_backend() -> None:
    """Compose no copia el .env al contenedor: sin esta lista, AI_TIMEOUT_SECONDS y compañía
    del .env se ignoraban y el backend usaba siempre los valores por defecto."""
    for name in (
        "AI_TIMEOUT_SECONDS",
        "AI_MAX_RETRIES",
        "OLLAMA_NUM_CTX",
        "OLLAMA_KEEP_ALIVE",
        "CAREER_URL_FETCH_ENABLED",
        "CAREER_FETCH_TIMEOUT_SECONDS",
    ):
        assert re.search(rf'^\s+{name}: "\$\{{{name}:-[^}}]+\}}"$', BACKEND, re.MULTILINE), name


# Variables de seguridad y límites que el .env debe poder fijar en el contenedor (ADR-0040).
SECURITY_VARIABLES = (
    "NEXARO_ENV",
    "COOKIE_SECURE",
    "ALLOWED_ORIGINS",
    "LOG_LEVEL",
    "LOG_FORMAT",
    "CHAT_REQUESTS_PER_MINUTE",
    "CHAT_MAX_CONCURRENT",
    "CHAT_MAX_CONCURRENT_PER_USER",
    "MAX_BODY_BYTES",
    "FILE_MAX_BYTES",
    "FILE_QUOTA_BYTES",
    "AI_MAX_INPUT_CHARS",
    "AI_MAX_OUTPUT_TOKENS",
    "AI_TIMEOUT_SECONDS",
    "AI_MAX_RETRIES",
    "OBSIDIAN_REQUESTS_PER_MINUTE",
    "CAREER_URL_FETCH_ENABLED",
    "CAREER_FETCH_TIMEOUT_SECONDS",
    "CAREER_FETCH_MAX_BYTES",
    "IAM_SESSION_IDLE_TIMEOUT",
    "IAM_REAUTH_WINDOW_SECONDS",
    "IAM_MFA_REQUIRED_FOR_ADMINS",
    "IAM_TOTP_ENCRYPTION_KEY",
    "IAM_WEBAUTHN_RP_ID",
    "IAM_WEBAUTHN_ORIGIN",
    "IAM_RECOVERY_TOKEN_TTL",
    "IAM_PASSWORD_BREACH_CHECK",
    "IAM_MAIL_BACKEND",
    "IAM_PUBLIC_BASE_URL",
)
CLOUD_VARIABLES = ("AI_ALLOW_CLOUD", "AI_PROVIDER_ORDER", "BEDROCK_MODEL_ID", "SAGEMAKER_ENDPOINT")


def _compose_default(name: str) -> str:
    match = re.search(rf'^\s+{name}: "\$\{{{name}:-([^}}]*)\}}"$', BACKEND, re.MULTILINE)
    assert match, f"{name} no llega del .env al backend"
    return match.group(1)


def test_security_settings_from_env_reach_the_backend_with_the_same_defaults() -> None:
    """Antes el .env no podía activar el modo producción ni ajustar los límites en Docker.
    El valor por defecto de compose debe ser el mismo que el de Settings: si no, quien no toque
    el .env tendría en Docker otra configuración que en local sin avisar."""
    from nexaro_core.config import Settings

    fields = {field.alias: field for field in Settings.model_fields.values() if field.alias}
    for name in SECURITY_VARIABLES:
        compose_value = _compose_default(name)
        if name == "ALLOWED_ORIGINS":
            continue  # el de compose usa el puerto publicado (8001), es intencionado
        parsed = Settings(**{name: compose_value}).model_dump(by_alias=True)[name]
        assert parsed == fields[name].default, (name, compose_value, fields[name].default)


def test_cloud_settings_never_reach_the_local_container() -> None:
    for name in CLOUD_VARIABLES:
        assert f"{name}:" not in BACKEND, name


# Variables de Settings que compose NO pasa, cada una a propósito. Una variable nueva de Settings
# tiene que ir a compose.yaml o a esta lista: antes, olvidarla la dejaba sin efecto en Docker.
NOT_IN_COMPOSE = {
    # Fijas en la imagen.
    "FRONTEND_PATH",
    # Nube: este despliegue es solo local.
    "AI_ALLOW_CLOUD",
    "AI_PROVIDER_ORDER",
    "AI_CLOUD_MONTHLY_BUDGET_USD",
    "AWS_REGION",
    "BEDROCK_MODEL_ID",
    "BEDROCK_PRICE_INPUT_PER_1K",
    "BEDROCK_PRICE_OUTPUT_PER_1K",
    "SAGEMAKER_ENDPOINT",
    "SAGEMAKER_MAX_REQUEST_COST_USD",
    # Ajuste fino: en Docker valen los de Settings. Pasarlas exige tratar «» como vacío.
    "OLLAMA_NUM_THREAD",
    "OUTPUT_TOKENS_SHORT",
    "OUTPUT_TOKENS_DEFAULT",
    "OUTPUT_TOKENS_CODE",
    "CHAT_HISTORY_MAX_CHARS",
    "CHAT_ATTACHMENT_MAX_CHARS",
    "FACTORY_VAT_PERCENT",
    "FACTORY_HOURLY_RATE",
    "FACTORY_CONTINGENCY_PERCENT",
    "AI_BREAKER_THRESHOLD",
    "AI_BREAKER_COOLDOWN_SECONDS",
    "CONTROL_LOG_BUFFER",
    "CONTROL_REQUESTS_PER_MINUTE",
    "OBSIDIAN_MAX_NOTE_BYTES",
    "OBSIDIAN_MAX_FILES",
    "IAM_WEBAUTHN_RP_NAME",
    "IAM_MAIL_OUTBOX_PATH",
}


def test_every_setting_reaches_the_backend_or_is_excluded_on_purpose() -> None:
    from nexaro_core.config import Settings

    aliases = {field.alias for field in Settings.model_fields.values() if field.alias}
    passed = set(re.findall(r"^      ([A-Z][A-Z0-9_]*):", BACKEND, re.MULTILINE))
    assert aliases - passed == NOT_IN_COMPOSE


def test_optional_features_can_be_enabled_from_env_and_are_off_by_default() -> None:
    from nexaro_core.config import Settings

    names = ("EMBEDDING_MODEL", "MCP_SERVERS", "NEXARO_ROUTER_QUALITY_FILE")
    assert [_compose_default(name) for name in names] == ["", "", ""]
    settings = Settings(**dict.fromkeys(names, ""))  # lo que recibe el contenedor sin .env
    assert (settings.embedding_model, settings.mcp_servers) == ("", "")
    assert settings.router_quality_file is None
