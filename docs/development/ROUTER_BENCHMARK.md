# Benchmark del router: Python frente a Rust (PyO3)

`scripts/bench_router.py` mide el router Python (`ai_gateway.router.select_model`) y la extensión opcional `nexaro_router_native` con mensajes sintéticos. No usa modelos, red ni base de datos.

```bash
maturin develop --release --manifest-path bindings/python-router/Cargo.toml   # opcional
PYTHONPATH=packages python scripts/bench_router.py --json bench.json          # ~30 s
```

Sin la extensión se mide solo Python. Opciones: `--iterations`, `--threads`, `--workloads short_30 general_500 long_4k max_32k`.

## Método

| Métrica | Cómo se mide |
|---|---|
| p50/p95/p99 | Cada muestra es la media de un lote de 20 llamadas: una llamada de Rust (~0,1–0,5 µs) dura menos que el error del temporizador. Hay un presupuesto de unos 1,5 s por medición, con un mínimo de 5 lotes. |
| Throughput | Llamadas por segundo en un hilo, y con `--threads` hilos (4 por defecto). |
| Memoria | Pico de memoria Python transitoria de una llamada (`tracemalloc`). **No incluye el heap de Rust**: para la extensión solo refleja el coste del lado Python. |
| Coste de serialización | Router avanzado: ida y vuelta JSON en Python, llamada Rust con la cadena ya codificada y total. |
| Frontera PyO3 | `classify_task("")`, que casi no trabaja: es el coste mínimo de cruzar la frontera. |

## Resultados de referencia (2026-12-06)

Entorno: Linux x86_64, **2 vCPU compartidas**, Python 3.12.3, Rust 1.97 `--release`. La varianza entre ejecuciones en esta máquina compartida llega a ~2× en las llamadas de menos de 1 µs: repite la medición en tu equipo antes de sacar conclusiones.

### Router simple (paridad 1:1 con `main`)

| Carga | Impl. | p50 | p95 | Llamadas/s (1 hilo) | Llamadas/s (4 hilos) |
|---|---|---|---|---|---|
| 30 caracteres | Python | 2,7 µs | 4,4 µs | 320 000 | 288 000 |
| | Rust | 0,45 µs | 0,47 µs | 2 120 000 | 1 350 000 |
| 500 caracteres, sin palabras clave | Python | 115 µs | 165 µs | 8 200 | 7 700 |
| | Rust | 3,6 µs | 4,9 µs | 265 000 | 238 000 |
| 4 000 caracteres | Python | 643 µs | 839 µs | 1 500 | 1 340 |
| | Rust | 16,6 µs | 18,5 µs | 59 000 | 57 000 |
| 32 000 caracteres (máximo de entrada) | Python | 8,1 ms | 9,0 ms | 128 | 116 |
| | Rust | 184 µs | 229 µs | 5 200 | 5 100 |

Pico de memoria Python por llamada: unos 1,3 KB con Python y unos 250 B con Rust (solo la parte Python).

### Frontera Python/Rust

- Frontera PyO3 mínima: **0,09 µs** (Python sin trabajo: 0,18 µs). Cruzar la frontera no es el coste relevante.
- Router avanzado con frontera JSON (p50):

| Carga | Ida y vuelta JSON (Python) | Rust desde la cadena JSON | Total |
|---|---|---|---|
| 30 caracteres | 4,2 µs | 5,2 µs | 12,1 µs |
| 500 caracteres | 5,9 µs | 13,4 µs | 22,0 µs |
| 4 000 caracteres | 17,3 µs | 52,6 µs | 65,9 µs |
| 32 000 caracteres | 97 µs | 491 µs | 558 µs |

En mensajes cortos, la serialización JSON supone más de la mitad del coste total del router avanzado. El router avanzado Python vive en la PR #79 y no se mide aquí.

## Lectura

1. **Rust es entre 6× y 45× más rápido** en el router simple. Hecho medido en este entorno.
2. **Con varios hilos no aumenta el throughput**: la extensión no libera el GIL (`allow_threads`). Con llamadas de microsegundos no compensa liberarlo, pero hay que tenerlo en cuenta si se mueve a Rust trabajo de milisegundos.
3. **Impacto extremo a extremo**: una respuesta de Ollama tarda segundos. El router Python cuesta como máximo unos 8 ms con 32 000 caracteres y menos de 1 ms con mensajes de hasta 4 000. Es menos del 1 % de la petición. **No hay una ganancia apreciable para el usuario** que justifique activar Rust como decisor por rendimiento.
4. **El coste de Python crece con la longitud** porque `re` prueba las ~30 alternativas en cada posición. Si alguna vez importara, una alternativa sin Rust sería reducir el texto analizado (por ejemplo, los primeros N caracteres). Es un cambio de semántica y requiere su propia decisión.
5. **Interfaz**: con la frontera JSON, la serialización pesa tanto como el cálculo en mensajes cortos. El contrato v1 (#113) pide interfaces gruesas y tipadas; una función PyO3 con argumentos tipados, como el router simple, evitaría ese coste.
