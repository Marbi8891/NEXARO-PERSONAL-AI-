# APEX — estado de implementación

Solo módulos APEX. El estado del producto está en [/IMPLEMENTATION_STATUS.md](../../IMPLEMENTATION_STATUS.md).

| Hito | Estado | Código | Tests | Docs | Fecha |
|---|---|---|---|---|---|
| A0 Auditoría y arquitectura | Implemented | — | — | AUDIT, MASTER_ARCHITECTURE, MASTER_ROADMAP | 2026-11-30 |
| A1 Monitor de recursos | Implemented | `OllamaProvider.loaded_models` (`/api/ps`), `Gateway.loaded_models`, `system_status` (`ollama.loaded`, `generations`), panel Operaciones | `test_ollama_provider.py`, `test_ops_status.py`, `test_abuse_limits.py`, E2E «operaciones» | OPERATIONS.md 6 bis, API.md | 2026-11-30 |
| A3 Registro de modelos | Implemented | `OllamaProvider.show_model` (`/api/show`), `Gateway.model_details`, `UsageStore.per_model`, `nexaro_api/model_registry.py`, `GET /api/admin/models/registry`, Administración → Modelos | `test_model_registry.py`, `test_ollama_provider.py`, E2E «modelos», navegador (sin desbordar) | API.md | 2026-11-30 |
| A2, A4-A13 | Planned / Blocked | — | — | MASTER_ROADMAP | — |
