# Benchmark del Circuit Breaker Python/Rust

Estado: herramienta de medición; no activa Rust en el gateway.

## Objetivo

Comparar, en el mismo equipo y con las mismas secuencias, tres implementaciones: la máquina de estados Python (`python`), el binding Rust/PyO3 (`rust`) y el crate Rust sin Python ni PyO3 (`rust_native`). La diferencia entre `rust` y `rust_native` es el coste del binding: llamada desde Python, conversión de tipos, llamada al reloj Python y sincronización. El benchmark mide el coste local del Circuit Breaker; no representa la latencia completa de NEXARO, la red ni el proveedor de modelos.

## Preparación

Desde la raíz del repositorio:

```bash
python -m venv .venv
# Activa el entorno virtual antes de continuar.
python -m pip install -r requirements/dev.txt "maturin>=1.9.4,<2.0"
maturin develop --release --manifest-path bindings/python-breaker/Cargo.toml
```

Compila el benchmark Rust nativo y ejecuta varias repeticiones:

```bash
cargo build --release -p nexaro-breaker --example breaker_bench
PYTHONPATH=packages python scripts/benchmark_rust_breaker.py \
  --iterations 50000 --warmup 5000 --repeats 5 --threads 1,2,4 \
  --require-native --rust-native-bin target/release/examples/breaker_bench \
  --output benchmark-results/rust-breaker.json
```

Con `--require-native` el script termina con código 2 si la extensión PyO3 no está cargada; la CI lo usa para que el smoke test no pase midiendo solo Python. Sin ese flag, si la extensión no está instalada, el script mide Python, lo avisa por stderr y lo registra en `native_extension`. Si la extensión está presente pero la fábrica opcional no devuelve la implementación nativa, el benchmark termina con error en lugar de presentar una comparación falsa.

`psutil` es opcional. Si está instalado, se registra la variación de RSS del proceso; si no, ese campo queda como `null`. El resto de métricas no depende de esa biblioteca.

## Escenarios

- `timer_overhead`: secuencia vacía. Es el coste del propio bucle de medición en cada implementación; las latencias de los demás escenarios deben leerse por encima de ese suelo (en Rust nativo, una operación cuesta menos que el temporizador).
- `closed_allow`: admisión normal con el breaker cerrado.
- `failure_success`: registrar un fallo y restablecer el breaker tras una respuesta correcta.
- `open_reject`: abrir el breaker y comprobar que rechaza tráfico durante el cooldown.
- `half_open_probe`: permitir una única sonda con cooldown cero y rechazar la segunda.

Escenarios de contención (`--threads`, por defecto `1,2,4`; `--threads ''` los omite): N hilos comparten un breaker con umbral `4294967295`.

- `contended_allow_tN`: `allow()` con el breaker cerrado.
- `contended_failure_tN`: `failure()`; al final se comprueba que no se ha perdido ninguna actualización.

En `python` y `rust` los hilos son hilos de Python y el GIL serializa las llamadas: miden el coste del lock bajo el GIL, no paralelismo. En `rust_native` son hilos del sistema con `Arc<Mutex<CircuitBreaker>>`, el mismo modelo de sincronización que usa el binding, y sí miden contención real del mutex.

Cada muestra mide una secuencia completa. El JSON indica cuántas operaciones contiene cada muestra para evitar comparar tasas con distinto número de llamadas.

## Métricas

- Latencia p50, p95 y p99 por secuencia, en nanosegundos.
- Media de latencia por secuencia.
- Secuencias y operaciones por segundo.
- Tiempo de CPU del proceso.
- Variación de RSS, si `psutil` está instalado.

`rust_native` no registra CPU ni RSS (`null`): se ejecuta en un proceso aparte y solo mide latencia y tasa.

`summary` agrega las repeticiones: mediana de p50, p95, p99, media y operaciones por segundo por implementación y escenario, más `p50_spread_pct`, la dispersión del p50 entre repeticiones ((máx − mín) / mediana). Las cifras de cada repetición siguen en `runs`.

El RSS es una medida gruesa del proceso completo, no una medición aislada de la memoria nativa del breaker. Las repeticiones alternan el orden de las implementaciones para reducir el sesgo por orden de ejecución.

## Cómo interpretar los resultados

Compara las medianas de `summary`, no una repetición suelta. En una máquina compartida una sola ejecución puede variar varias decenas por ciento; cualquier diferencia menor que `p50_spread_pct` no es concluyente. Usa al menos 5 repeticiones.

Compara resultados obtenidos en el mismo equipo, con la misma versión de Python, la misma compilación `--release`, el mismo número de iteraciones y el equipo sin cargas externas importantes. Conserva el JSON completo y registra cualquier cambio de hardware, sistema operativo o versión de toolchain.

No habilites Rust en el gateway basándote únicamente en este microbenchmark. Antes de proponer un cambio de implementación predeterminada hacen falta pruebas de carga concurrente, integración extremo a extremo, estabilidad y consumo en un entorno representativo, además de un procedimiento de rollback. Python continúa siendo la implementación predeterminada.
