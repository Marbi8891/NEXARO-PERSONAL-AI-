# Desarrollo Rust en NEXARO

## Requisitos

- Rust 1.85.0 o posterior.
- Cargo.
- Python 3.12 para la suite existente.

La versión mínima se declara en `Cargo.toml` (`rust-version = "1.85"`). La CI instala esa versión mínima para comprobar que el workspace no utiliza accidentalmente APIs más nuevas.

## Comandos

Desde la raíz del repositorio:

```bash
cargo fmt --all -- --check
cargo clippy --workspace --all-targets -- -D warnings
cargo test --workspace --all-targets
```

Para trabajar en un crate concreto:

```bash
cargo test -p nexaro-contracts
```

## Contratos compartidos

El crate `nexaro-contracts` contiene DTOs Rust que reflejan los esquemas públicos actuales del AI Gateway en `packages/ai_gateway/schemas.py`.

El archivo `contracts/fixtures/completion-request.json` es la fixture compartida:
- Rust la deserializa, valida y vuelve a serializar en los tests del crate.
- Python la valida con Pydantic en `tests/unit/test_cross_language_contracts.py`.

Si cambia el contrato en cualquiera de los dos lenguajes, actualiza ambos modelos y conserva la fixture como prueba de compatibilidad. No cambies nombres de campos ni semántica sin versionar el contrato.

## Límites de esta fase

- FastAPI sigue siendo el backend desplegado.
- No se cambia Dockerfile, Compose, base de datos ni frontend.
- El crate de contratos todavía no sustituye al gateway Python.
- No se añade comunicación gRPC ni un servicio Python separado.
- No se declara paridad de runtime hasta migrar un caso de uso completo y probarlo.

La siguiente fase debe escoger un módulo vertical de bajo acoplamiento, documentar su contrato actual y demostrar equivalencia antes de enrutar tráfico al componente Rust.

### Compatibilidad de enteros JSON

Python declara `max_output_tokens` como `int | None` con `gt=0` y admite enteros positivos arbitrariamente grandes. El DTO Rust utiliza `Option<serde_json::Number>` con la feature `arbitrary_precision`, por lo que conserva enteros JSON grandes sin truncarlos a `u32` o `u64`. Las pruebas usan `2**128` y verifican que la serialización conserva el valor numérico exacto.

Los contadores `prompt_tokens`, `tokens`, `input_tokens` y `output_tokens` también utilizan `serde_json::Number`, porque los modelos Python no limitan su rango ni su signo. Las pruebas cubren valores grandes positivos y negativos.

La validación Rust exige un entero JSON positivo para `max_output_tokens`. La coerción de tipos de Pydantic (por ejemplo, cadenas numéricas o floats integrales) no forma parte del contrato JSON estricto entre servicios y debe mantenerse fuera de esos mensajes.
