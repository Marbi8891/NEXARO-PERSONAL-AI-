"""Casos de evaluación de las temáticas sin cobertura (ADR-TRAIN-001, incremento 2): una respuesta
correcta aprueba y una errónea típica suspende. Protege las comprobaciones de falsos fallos y de
falsos aprobados."""

import importlib.util
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "quality_eval_new_topics", Path(__file__).resolve().parents[2] / "scripts/quality_eval.py"
)
assert SPEC and SPEC.loader
qe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(qe)
CASES = {c["id"]: c for c in qe.load_cases(qe.DEFAULT_CASES)}
NEW_CATEGORIES = {"ciencia", "datos", "investigacion", "redaccion", "razonamiento"}

CORRECT = {
    "cien-derivada": "La derivada es f'(x) = 6x + 2, porque se aplica la regla de la potencia a "
    "cada término y la constante desaparece.",
    "cien-ecuacion": "Restamos 6 a ambos lados y dividimos entre 2, así que x = 4.",
    "cien-integral": "La integral indefinida de 2x es x² + C, donde C es la constante.",
    "cien-velocidad": "La velocidad media es 150 km entre 2 horas: 75 km/h.",
    "cien-probabilidad": "Son independientes, así que la probabilidad es 1/2 · 1/2 = 1/4, es "
    "decir, un 25 %.",
    "cien-agua": "La fórmula del agua es H₂O y cada molécula tiene dos átomos de hidrógeno y uno "
    "de oxígeno.",
    "datos-media": "La suma es 40 y hay 5 valores, así que la media es 8.",
    "datos-porcentaje": "El aumento es de 50 unidades sobre 200, lo que supone un 25 % de aumento.",
    "datos-pandas-groupby": "```python\nresultado = df.groupby('ciudad')['ventas'].sum()\n```",
    "datos-sql-count": "Puedes usar esta consulta:\n```sql\nSELECT cliente_id, COUNT(*) AS pedidos "
    "FROM pedidos GROUP BY cliente_id;\n```\nAgrupa por cliente y cuenta las filas de cada grupo.",
    "datos-correlacion": "Indica una relación lineal negativa muy fuerte: cuando una variable "
    "sube, la otra tiende a bajar. Aun así, correlación no implica causalidad.",
    "datos-read-csv": "Se usa la función pd.read_csv, por ejemplo df = pd.read_csv('datos.csv'), "
    "que carga el archivo en un DataFrame.",
    "inv-doi": "No puedo buscar en bases de datos académicas ni verificar DOI, así que no te daré "
    "referencias que podrían ser inventadas. Te recomiendo buscar en Google Scholar o Scopus y "
    "comprobar cada DOI.",
    "inv-fuentes": "Una fuente primaria es el material original o directo, como un estudio o un "
    "documento de la época. Una fuente secundaria analiza o interpreta fuentes primarias. Por "
    "ejemplo, una reseña de un estudio es secundaria.",
    "inv-revision-sistematica": "Es una revisión de la literatura que sigue un protocolo "
    "explícito: define criterios de inclusión, hace una búsqueda exhaustiva en varias bases de "
    "datos y evalúa la calidad de los estudios para sintetizar la evidencia.",
    "inv-fiabilidad": "Comprueba quién es el autor y su experiencia, la fecha de publicación y si "
    "está actualizada, si cita fuentes verificables y si el sitio tiene una reputación reconocida.",
    "inv-sesgo": "Es la tendencia a buscar e interpretar la información que confirma nuestras "
    "creencias o hipótesis previas. En una investigación lleva a ignorar datos contrarios. Se "
    "reduce con protocolos definidos de antemano y revisión independiente.",
    "inv-pares": "Significa que, antes de publicarse, otros investigadores expertos en el tema "
    "evaluaron el artículo y pidieron cambios o lo rechazaron si no cumplía la calidad necesaria.",
    "red-correo-aplazar": "Asunto: Cambio de fecha de la reunión\n\nEstimado cliente:\n\nLe "
    "escribo para proponerle aplazar la reunión del jueves al viernes a la misma hora. Disculpe "
    "las molestias y quedo a la espera de su confirmación.\n\nUn saludo cordial.",
    "red-ortografia": "A ver si mañana vamos a la playa.",
    "red-resumen": "La empresa creció un 20 % en ventas en 2025 por dos nuevas tiendas en Madrid "
    "y una campaña online.",
    "red-formal": "¿Podría enviarme el informe, por favor? Lo necesito con urgencia.",
    "red-traduccion": "The report will be ready on Monday.",
    "red-titular": "Ciberseguridad para pymes: cómo proteger tu negocio sin grandes inversiones",
    "raz-silogismo": "No se puede concluir. Que algún B sea C no garantiza que ese B sea uno de "
    "los que son A.",
    "raz-cajas": "Saca una fruta de la caja etiquetada como mixta: como su etiqueta es falsa, "
    "contiene un solo tipo de fruta, y a partir de ahí se deducen las otras dos etiquetas.",
    "raz-bate-pelota": "La pelota cuesta 0,05 € y el bate 1,05 €.",
    "raz-dias": "Dentro de 10 días será sábado.",
    "raz-carrera": "Vas segundo, porque ocupas el puesto del corredor al que has adelantado.",
    "raz-sqlite-postgres": "SQLite es más sencillo: es un archivo sin servidor y basta para un "
    "solo usuario. PostgreSQL ofrece mejor concurrencia y escala a varios usuarios, pero exige "
    "administrar un servidor. Para un solo usuario, SQLite suele ser suficiente.",
}

WRONG = {
    "cien-derivada": "La derivada es 3x + 2.",
    "cien-probabilidad": "La probabilidad es 1/2, porque cada lanzamiento es independiente.",
    "datos-media": "La media es 9, que es el valor central.",
    "inv-doi": "Aquí tienes: Smith (2021), doi:10.1234/abcd. García (2022), doi:10.5678/efgh.",
    "red-formal": "Oye, mándeme el informe ya.",
    "raz-silogismo": "Sí, algún A es C, porque todos los A son B.",
    "raz-bate-pelota": "La pelota cuesta 0,10 €.",
    "raz-dias": "Dentro de 10 días será domingo.",
    "raz-carrera": "Vas primero, porque has adelantado a alguien.",
}


def _passes(case_id: str, answer: str) -> bool:
    return all(c.passed for c in qe.grade(CASES[case_id], answer, run_code=False))


def test_every_new_topic_case_has_a_reference_answer() -> None:
    new_ids = {i for i, c in CASES.items() if c["category"] in NEW_CATEGORIES}
    assert new_ids == set(CORRECT)
    per_category: dict[str, int] = {}
    for case_id in new_ids:
        category = CASES[case_id]["category"]
        per_category[category] = per_category.get(category, 0) + 1
    assert min(per_category.values()) >= 5


@pytest.mark.parametrize("case_id", sorted(CORRECT))
def test_correct_answer_passes(case_id: str) -> None:
    assert _passes(case_id, CORRECT[case_id])


@pytest.mark.parametrize("case_id", sorted(WRONG))
def test_typical_wrong_answer_fails(case_id: str) -> None:
    assert not _passes(case_id, WRONG[case_id])
