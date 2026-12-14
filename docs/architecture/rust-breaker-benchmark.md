# Benchmark del Circuit Breaker Python/Rust

Estado: herramienta de medición; no activa Rust en el gateway.

## Objetivo

Comparar la máquina de estados Python con el binding Rust/PyO3 en el mismo equipo y con las mismas secuencias. El benchmark mide el coste local del Circuit Breaker; no representa la latencia completa de NEXARO, la red ni el proveedor de modelos.

## Preparación

Desde la raíz del repositorio:

```bash
python -m venv .venv
# Activa el entorno virtual antes de continuar.
python -m pip install -r requirements/dev.txt "maturin>=1.9.4,<2.0"
maturin develop --release --manifest-path bindings/python-breaker/Cargo.toml
```

Ejecuta varias repeticiones:

```bash
PYTHONPATH=packages python scripts/benchmark_rust_breaker.py \
  --iterations 50000 --warmup 5000 --repeats 5 \
  --output benchmark-results/rust-breaker.json
```

Si la extensión no está instalada, el script mide Python y deja constancia de que Rust no está disponible. Si la extensión está presente pero la fábrica opcional no devuelve la implementación nativa, el benchmark termina con error en lugar de presentar una comparación falsa.

`psutil` es opcional. Si está instalado, se registra la variación de RSS del proceso; si no, ese campo queda como `null`. El resto de métricas no depende de esa biblioteca.

## Escenarios

- `closed_allow`: admisión normal con el breaker cerrado.
- `failure_success`: registrar un fallo y restablecer el breaker tras una respuesta correcta.
- `open_reject`: abrir el breaker y comprobar que rechaza tráfico durante el cooldown.
- `half_open_probe`: permitir una única sonda con cooldown cero y rechazar la segunda.

Cada muestra mide una secuencia completa. El JSON indica cuántas operaciones contiene cada muestra para evitar comparar tasas con distinto número de llamadas.

## Métricas

- Latencia p50, p95 y p99 por secuencia, en nanosegundos.
- Media de latencia por secuencia.
- Secuencias y operaciones por segundo.
- Tiempo de CPU del proceso.
- Variación de RSS, si `psutil` está instalado.

El RSS es una medida gruesa del proceso completo, no una medición aislada de la memoria nativa del breaker. La ejecución es secuencial (`concurrency=1`); no mide contención entre hilos ni rendimiento concurrente. Las repeticiones alternan el orden Python/Rust para reducir el sesgo por orden de ejecución.

## Cómo interpretar los resultados

Compara resultados obtenidos en el mismo equipo, con la misma versión de Python, la misma compilación `--release`, el mismo número de iteraciones y el equipo sin cargas externas importantes. Conserva el JSON completo y registra cualquier cambio de hardware, sistema operativo o versión de toolchain.

No habilites Rust en el gateway basándote únicamente en este microbenchmark. Antes de proponer un cambio de implementación predeterminada hacen falta pruebas de carga concurrente, integración extremo a extremo, estabilidad y consumo en un entorno representativo, además de un procedimiento de rollback. Python continúa siendo la implementación predeterminada.
