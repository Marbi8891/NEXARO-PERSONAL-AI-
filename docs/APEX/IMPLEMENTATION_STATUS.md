# APEX — estado de implementación

Solo módulos APEX. El estado del MVP está en [/IMPLEMENTATION_STATUS.md](../../IMPLEMENTATION_STATUS.md).

| Hito | Estado | Código | Tests | Docs | Fecha |
|---|---|---|---|---|---|
| A0 Auditoría y arquitectura | Implemented | — | — | AUDIT, MASTER_ARCHITECTURE, MASTER_ROADMAP | 2026-11-30 |
| A1 Monitor de recursos | Implemented | `OllamaProvider.loaded_models` (`/api/ps`), `Gateway.loaded_models`, `system_status` (`ollama.loaded`, `generations`), panel Operaciones | `test_ollama_provider.py`, `test_ops_status.py`, `test_abuse_limits.py`, E2E «operaciones» | OPERATIONS.md 6 bis, API.md | 2026-11-30 |
| A2-A13 | Planned / Blocked | — | — | MASTER_ROADMAP | — |
