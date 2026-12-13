"""Embedder falso para NEXARO Knowledge (ADR-0058): determinista y con sinónimos.

Cada palabra se asigna a un «concepto» (una dimensión). Palabras distintas del mismo concepto
(«coche», «automóvil», «vehículo») dan vectores parecidos aunque no compartan raíz: justo lo que
BM25 no puede encontrar y la vía semántica sí.
"""

import unicodedata

CONCEPTS = {
    "vehiculo": ("coche", "automovil", "vehiculo", "turismo", "carro"),
    "mascota": ("perro", "can", "cachorro", "mascota"),
    "dinero": ("fianza", "deposito", "garantia", "dinero"),
    "comida": ("tortilla", "huevos", "patatas", "receta"),
}
WORD_TO_DIM = {w: i for i, words in enumerate(CONCEPTS.values()) for w in words}
DIMENSIONS = len(CONCEPTS) + 1  # la última: palabras sin concepto (ruido común)


def _fold(word: str) -> str:
    folded = unicodedata.normalize("NFKD", word.lower())
    return "".join(c for c in folded if not unicodedata.combining(c) and c.isalpha())


def vector_for(text: str, dimensions: int = DIMENSIONS) -> list[float]:
    vector = [0.0] * dimensions
    for raw in text.split():
        word = _fold(raw)
        if word in WORD_TO_DIM:
            vector[WORD_TO_DIM[word] % dimensions] += 1.0
        elif word:  # palabras sin concepto: pesan poco, como en un modelo real
            vector[-1] += 0.1
    if not any(vector):
        vector[-1] = 1.0
    return vector


class FakeEmbedder:
    """Callable con la firma de `Gateway.embed`. Cuenta llamadas y puede fallar a demanda."""

    def __init__(self, dimensions: int = DIMENSIONS) -> None:
        self.dimensions = dimensions
        self.calls: list[list[str]] = []
        self.fail: Exception | None = None

    async def __call__(self, model: str, texts: list[str], *, timeout: float) -> list[list[float]]:
        self.calls.append(list(texts))
        if self.fail is not None:
            raise self.fail
        return [vector_for(t, self.dimensions) for t in texts]
