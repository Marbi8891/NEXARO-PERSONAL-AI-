# Adaptador opcional Rust/Python para NEXARO Router

## Alcance

Esta fase añade un binding PyO3 para el router determinista existente en crates/nexaro-router. No conecta Rust al gateway ni modifica el comportamiento predeterminado.

## Interfaz

- Módulo nativo: nexaro_router_native.
- Funciones: classify_task(message) y select_model_native(message, installed, overrides=None, task=None).
- El binding recibe nombres de modelos instalados desde Python. No consulta proveedores, red, configuración ni base de datos.
- La salida conserva tarea, modelo, motivo y estado de fallback.

## Activación

packages/ai_gateway/rust_router.py expone funciones explícitas con use_rust=True. Si la extensión no está instalada o no se puede cargar, utiliza Python. El valor predeterminado es Python.

Los errores producidos después de cargar y ejecutar la extensión no se silencian: deben corregirse, no ocultarse mediante un fallback que podría encubrir divergencias.

## Paridad

La extensión y Python consumen contracts/fixtures/router-cases.json. La CI compila el módulo con Maturin y ejecuta los mismos casos de clasificación y selección en ambos lenguajes.

## Límite conocido

El binding inicial refleja la versión determinista del router presente en main. La PR #79 incorpora selección por complejidad, metadatos de capacidades y candidatos de fallback. Antes de integrar esta extensión en el gateway, habrá que portar esa semántica al crate Rust y ampliar los contratos compartidos. Este adaptador no debe activarse en el gateway mientras esa paridad no exista.
