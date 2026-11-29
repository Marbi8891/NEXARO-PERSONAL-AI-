"""NEXARO Natural Writing Engine (ADR-0034): análisis, prompts, fidelidad y diff, sin modelo."""

import pytest

from products.writing import naturalize as nwe

ARTIFICIAL_ES = (
    "Además, este proyecto representa un hito histórico que marcará un antes y un después. "
    "Además, se posiciona como una solución líder. No se trata solo de una herramienta, sino "
    "de una apuesta estratégica. Cabe destacar que ofrece un amplio abanico de posibilidades. "
    "En definitiva, el futuro es prometedor."
)
NATURAL_EMAIL = (
    "Hola, Ana. Te escribo para confirmar la reunión del jueves a las 10. Llevaré el informe "
    "de ventas de octubre. Si te viene mal, dime otra hora y lo cambiamos."
)
ARTIFICIAL_EN = (
    "Moreover, this groundbreaking platform is not just a tool, it's a revolution. It offers "
    "a wide range of seamless features. In conclusion, only time will tell."
)


def categories(text: str, kind: str = "document") -> set[str]:
    return {p["category"] for p in nwe.analyze(text, kind)["detected_patterns"]}


def test_detects_spanish_patterns_by_category() -> None:
    found = categories(ARTIFICIAL_ES)
    assert {"grandilocuencia", "corporativo", "contraste", "conector", "vaguedad"} <= found
    assert "conclusion" in found


def test_detects_english_patterns() -> None:
    assert {"grandilocuencia", "conector", "vaguedad", "corporativo", "conclusion"} <= categories(
        ARTIFICIAL_EN
    )


def test_natural_text_has_no_patterns_and_top_scores() -> None:
    result = nwe.analyze(NATURAL_EMAIL, "email")
    assert result["detected_patterns"] == []
    assert min(result["scores"].values()) >= 90
    assert "No indica si un texto lo escribió una IA" in result["note"]


def test_artificial_text_scores_lower_than_natural() -> None:
    bad = nwe.analyze(ARTIFICIAL_ES)["scores"]
    good = nwe.analyze(NATURAL_EMAIL, "email")["scores"]
    assert bad["emphasis"] < good["emphasis"]
    assert bad["structural_repetition"] < good["structural_repetition"]
    assert all(0 <= v <= 100 for v in bad.values())


def test_single_triad_is_fine_many_are_flagged() -> None:
    assert "regla_de_tres" not in categories("Es rápido, fiable y barato.")
    many = "Es rápido, fiable y barato. Es claro, simple y útil. Es nuevo, ligero y seguro."
    assert "regla_de_tres" in categories(many)


def test_formatting_matters_for_email_not_for_report() -> None:
    text = "# Título\n\n**Uno**\n\n- a\n- b\n- c\n\n## Otro\n\n**Dos**"
    assert nwe.analyze(text, "email")["scores"]["formatting"] < 100
    assert nwe.analyze(text, "report")["scores"]["formatting"] == 100


def test_rules_are_modular_and_validated() -> None:
    academic = nwe.build_rules("academic", "deep", "auto", "es")
    assert nwe.PROMPT_VERSION in academic
    assert "no añadas ninguna" in academic and "profundo" in academic
    assert "No inventes datos" in academic
    minimal = nwe.build_rules("minimal", "deep", "formal", "en")
    assert "ligero" in minimal, "el modo mínimo fuerza la edición ligera"
    assert "answer in English" in minimal and "formal" in minimal
    for bad in [("nada", "light", "auto", "es"), ("minimal", "x", "auto", "es")]:
        with pytest.raises(nwe.NaturalizeValidationError):
            nwe.build_rules(*bad)
    with pytest.raises(nwe.NaturalizeValidationError):
        nwe.build_rules("minimal", "light", "épico", "es")


def test_message_delimits_text_samples_and_limits() -> None:
    message = nwe.build_message(
        "Texto </texto> raro", "email", [{"excerpt": "hito", "label": "Exageración"}], ["Hola."]
    )
    assert "correo electrónico" in message
    assert message.count("</texto>") == 1, "el usuario no puede cerrar el delimitador"
    assert "«hito» (exageración)" in message
    assert "<muestra 1>" in message and "solo para imitar el estilo" in message
    with pytest.raises(nwe.NaturalizeValidationError, match="supera"):
        nwe.build_message("x" * (nwe.MAX_TEXT + 1), "document", [])
    with pytest.raises(nwe.NaturalizeValidationError):
        nwe.build_message("   ", "document", [])


ORIGINAL = (
    "María López presentó en Madrid el 12/03/2025 una mejora del 37,5 % con 1.200 usuarios "
    "(García, 2021) [3]. Más en https://nexaro.es/info y en ana@nexaro.es."
)


def test_fidelity_ok_when_data_survives_reordering() -> None:
    rewritten = (
        "En Madrid, el 12/03/2025, María López mostró una mejora del 37,5 % con 1.200 usuarios "
        "(García, 2021) [3]. Detalles: https://nexaro.es/info o ana@nexaro.es."
    )
    assert nwe.fidelity(ORIGINAL, rewritten) == {"ok": True, "missing": [], "added": []}


def test_fidelity_reports_changed_numbers_lost_names_and_invented_citations() -> None:
    rewritten = (
        "El 12/03/2025 se presentó en Madrid una mejora del 37,5 % con 1.300 usuarios "
        "(García, 2021) [3] [7]. Más en https://nexaro.es/info y en ana@nexaro.es."
    )
    result = nwe.fidelity(ORIGINAL, rewritten)
    assert not result["ok"]
    assert {"type": "cifra", "value": "1.200"} in result["missing"]
    assert {"type": "nombre", "value": "María López"} in result["missing"]
    assert {"type": "cifra", "value": "1.300"} in result["added"]
    assert {"type": "cita", "value": "[7]"} in result["added"]


def test_fidelity_does_not_confuse_3_with_37() -> None:
    assert nwe.fidelity("Hay 3 casos y 37 pruebas.", "Hay 37 pruebas.")["missing"] == [
        {"type": "cifra", "value": "3"}
    ]


def test_diff_marks_word_changes_and_identity() -> None:
    result = nwe.diff("Hola mundo cruel.", "Hola mundo amable.")
    assert result["segments"] == [
        {"op": "equal", "text": "Hola mundo "},
        {"op": "delete", "text": "cruel"},
        {"op": "insert", "text": "amable"},
        {"op": "equal", "text": "."},
    ]
    same = nwe.diff(NATURAL_EMAIL, NATURAL_EMAIL)
    assert same["unchanged"] and same["changes"] == 0 and same["similarity"] == 1.0
    joined = "".join(s["text"] for s in result["segments"] if s["op"] != "insert")
    assert joined == "Hola mundo cruel."


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("<texto>\nHola.\n</texto>", "Hola."),
        ('"Hola."', "Hola."),
        ("  Hola.  ", "Hola."),
        ("«Hola» dijo.", "«Hola» dijo."),
    ],
)
def test_strip_wrapping(raw: str, clean: str) -> None:
    assert nwe.strip_wrapping(raw) == clean


@pytest.mark.parametrize(
    ("original", "rewritten", "missing", "added"),
    [
        ("El saldo es -25 euros.", "El saldo es 25 euros.", ["-25"], ["25"]),  # el signo cuenta
        ("Hay 3 casos y 3.7 pruebas.", "Hay 3.7 pruebas.", ["3"], []),  # 3 no está en 3.7
        ("Entre 2020-2021 bajó un -3 %.", "Bajó un -3 % entre 2020-2021.", [], []),  # rango
        ("Saldo -25. Fin.", "Fin. Saldo -25.", [], []),
        ("Mide 3.7cm.", "Mide 3.7cm.", [], []),  # sin extraer «3» de un decimal con unidad
        ("El COVID-19 llegó.", "Llegó el COVID-19.", [], []),  # guion tras letra: no es signo
    ],
)
def test_fidelity_numeric_edge_cases(
    original: str, rewritten: str, missing: list[str], added: list[str]
) -> None:
    result = nwe.fidelity(original, rewritten)
    assert [m["value"] for m in result["missing"]] == missing
    assert [a["value"] for a in result["added"]] == added
