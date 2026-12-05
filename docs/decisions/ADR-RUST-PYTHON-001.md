# ADR-001: colaboración híbrida Rust + Python

- **Estado:** aceptado como dirección objetivo; cada integración queda sujeta a validación.
- **Fecha:** 2026-12-05.
- **Contexto:** NEXARO AI utiliza Python/FastAPI para la aplicación y la coordinación de IA. El repositorio ya contiene un workspace Rust, contratos compartidos, un router determinista y un Circuit Breaker, además de un binding PyO3 opcional para este último.
- **Decisión:** mantener Python como plano de control y orquestación de API, agentes, workflows, políticas, permisos y proveedores. Utilizar Rust como plano de ejecución especializado para componentes deterministas o intensivos cuando exista una ventaja medida.
- **Integración:** PyO3 para funciones locales y síncronas; HTTP/JSON interno si un componente necesita proceso independiente. gRPC queda condicionado a una necesidad real de servicios separados.
- **Compatibilidad:** usar DTOs versionados y fixtures JSON compartidos. Mantener interfaces Python y fallback Python cuando la extensión Rust no esté disponible.
- **Seguridad:** las decisiones de autorización y los efectos secundarios permanecen bajo control del backend. Los módulos Rust no reciben autoridad adicional por el mero hecho de estar escritos en Rust.
- **Alternativas descartadas:** reescritura inmediata del backend en Rust; mantener todo en Python sin evaluar componentes adecuados para Rust; separar desde el inicio la aplicación en microservicios.
- **Consecuencias:** se necesitan toolchains y CI para ambos lenguajes, pruebas de paridad, benchmarks reproducibles, trazabilidad y rollback. No se cambia el esquema de datos ni el despliegue por esta decisión.
- **Restricciones:** Python sigue siendo predeterminado. Rust se activa de forma optativa en tests y entornos controlados. No se modifica el tráfico de producción ni se cambia el comportamiento por defecto sin revisión y autorización explícitas.
- **Primeros componentes:** validar el Circuit Breaker opcional y después estudiar el router Rust frente al router Python vigente, teniendo en cuenta la PR #79 de selección basada en complejidad.
