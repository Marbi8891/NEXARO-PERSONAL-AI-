# ADR: Arquitectura híbrida Rust + Python

- **Estado:** Aceptado como dirección objetivo; sujeto a validación por fases.
- **Fecha:** 2026-12-05
- **Contexto:** NEXARO está implementado como monolito modular Python 3.12/FastAPI. El proyecto necesita conservar sus capacidades de IA y, a la vez, mejorar rendimiento, seguridad de tipos y control de concurrencia en el backend.
- **Decisión:** usar Rust para el plano de control y los componentes de backend donde aporte garantías y rendimiento; mantener Python para ML/IA especializada cuando su ecosistema tenga una ventaja real. Mantener Ollama y proveedores como runtimes externos. Migrar incrementalmente y conservar contratos públicos.
- **Alternativas descartadas:** reescritura completa inmediata en Rust; mantener todo en Python sin evaluar componentes adecuados para Rust; convertir de inmediato todos los módulos en microservicios.
- **Consecuencias:** se necesitarán contratos entre lenguajes, CI para ambos toolchains, pruebas de equivalencia, estrategia de coexistencia y procedimientos de rollback. La complejidad operativa debe mantenerse limitada.
- **Restricciones:** no modificar `main` hasta que los cambios estén revisados y fusionados mediante PR; no migrar base de datos y backend en una misma fase; no retirar Python mientras siga siendo necesario para ML o integraciones.
- **Primer paso:** baseline, inventario completo y workspace Rust en una rama aislada. No se cambia el runtime de producción en esa primera fase.
