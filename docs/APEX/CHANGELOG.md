# APEX — cambios de arquitectura

## 2026-11-30 — A1
- El panel Operaciones muestra los modelos cargados en Ollama (`/api/ps`) y las generaciones en
  curso frente al límite. `ConcurrencyGuard.active()` ya no cuenta concesiones caducadas.
- La auditoría se corrige: CPU, memoria, disco, rendimiento por modelo y límite de concurrencia
  ya existían (`system_status.py`, `ConcurrencyGuard`); se completan en lugar de duplicarlos.

## 2026-11-30
- Fase 0: auditoría del repositorio, arquitectura objetivo y hoja de ruta por hitos (A0-A13).
  Se mantiene el gateway como único camino a los modelos y el monolito modular. La ejecución de
  acciones por agentes queda bloqueada hasta una decisión humana (A9).
