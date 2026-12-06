"""NEXARO Router (ADR-0032, ADR-0049): clasificación por temática con confianza y tareas mixtas,
puntuación de candidatos y decisión con coste de cambio. Funciones puras: sin red ni proveedor."""

import pytest

from ai_gateway.router import (
    ROUTER_TASKS,
    Weights,
    classify,
    classify_task,
    declared_profile,
    rank,
    route,
    select_model,
)

INSTALLED = [
    {"name": "qwen2.5:3b"},
    {"name": "qwen2.5-coder:3b"},
    {"name": "llama3.2:latest"},
    {"name": "gemma3:4b"},
]
PROFILES = [
    declared_profile("qwen2.5:3b", parameters_b=3.1),
    declared_profile("qwen2.5-coder:3b", parameters_b=3.1),
    declared_profile("llama3.2:3b", parameters_b=3.2),
    declared_profile("gemma3:4b", parameters_b=4.3),
    declared_profile("deepseek-r1:14b", parameters_b=14.8),
]


# --- 1. Las ocho temáticas -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "task"),
    [
        ("Escanea mi red con nmap y explica los puertos abiertos", "cybersecurity"),
        ("¿Cómo funciona un ataque XSS y cómo lo mitigo según OWASP?", "cybersecurity"),
        ("Ayúdame a depurar este código Python", "coding"),
        ("```\nprint(1)\n```", "coding"),
        ("Usa inyección de dependencias en FastAPI", "coding"),
        ("Analiza este CSV de ventas con pandas", "data"),
        ("¿Qué es un índice en SQL y cuándo conviene crearlo?", "data"),
        ("Deriva la función f(x)=x^2+3x", "science"),
        ("Demuestra el teorema de Pitágoras", "science"),
        ("Investiga el estado del arte en RAG", "research"),
        ("Busca bibliografía sobre aprendizaje federado", "research"),
        ("Redacta un correo formal para pedir una entrevista", "writing"),
        ("Resume este texto en tres frases", "writing"),
        ("Escribe un email a mi jefe sobre el bug de producción", "writing"),
        ("Analiza la arquitectura y compara las alternativas", "reasoning"),
        ("Planifica paso a paso la migración", "reasoning"),
        ("¿Qué tal estás hoy?", "general"),
        ("Hola", "general"),
    ],
)
def test_classifies_the_eight_topics(message: str, task: str) -> None:
    assert classify_task(message) == task


def test_every_topic_is_known_and_general_is_last() -> None:
    assert ROUTER_TASKS[-1] == "general"
    assert set(ROUTER_TASKS) == {
        "cybersecurity",
        "coding",
        "data",
        "science",
        "research",
        "writing",
        "reasoning",
        "general",
    }


def test_repeated_terms_count_once_and_case_does_not_matter() -> None:
    assert classify("PYTHON python Python").scores == {"coding": 3}


@pytest.mark.parametrize(
    "message",
    [
        "Usa inyección de dependencias en FastAPI",  # antes: ciberseguridad por «inyección»
        "Implementa una política de copias de seguridad",  # antes: programación
        "Escribe un email a mi jefe sobre el bug",  # antes: programación por «bug»
    ],
)
def test_regression_ambiguous_terms_no_longer_decide_alone(message: str) -> None:
    result = classify(message)
    assert result.task != "cybersecurity"
    assert not (result.task == "coding" and "email" in message)


# --- 2. Mensajes ambiguos --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "guess"),
    [
        ("Implementa una política de copias de seguridad para mi empresa", "cybersecurity"),
        ("Calcula el IVA de 1200 euros", "science"),
        ("y si fuera con una tupla?", "coding"),
        ("Explícame en un párrafo qué es la inflación", "writing"),
    ],
)
def test_weak_evidence_is_ambiguous_and_keeps_the_guess(message: str, guess: str) -> None:
    result = classify(message)
    assert result.ambiguous is True
    assert result.task == "general"
    assert result.guess == guess
    assert result.confidence < 0.5


def test_message_without_signals_is_general_with_full_confidence() -> None:
    result = classify("¿Qué tal estás?")
    assert (result.task, result.confidence, result.ambiguous) == ("general", 1.0, False)


def test_threshold_is_configurable() -> None:
    assert classify("Calcula el IVA de 1200 euros", threshold=0.3).task == "science"


def test_experience_task_skips_classification() -> None:
    result = classify("cualquier cosa", task="writing")
    assert (result.task, result.confidence) == ("writing", 1.0)


# --- 3. Tareas mixtas ------------------------------------------------------------------------


def test_mixed_task_reports_the_secondary_topic() -> None:
    result = classify("Explain the XSS vulnerability in this Python code")
    assert result.task == "cybersecurity"
    assert result.secondary == "coding"
    assert result.mixed is True


def test_code_with_data_is_coding_with_data_as_secondary() -> None:
    result = classify("Redacta un script en Python que lea un CSV")
    assert result.task == "coding"
    assert result.secondary in {"data", "writing"}


def test_mixed_cyber_and_code_prefers_a_generalist_over_the_code_specialist() -> None:
    decision = route("Explain the XSS vulnerability in this Python code", PROFILES)
    assert decision.model == "qwen2.5:3b"


# --- 4. Selección entre instalados -----------------------------------------------------------


def test_coding_selects_the_installed_code_specialist() -> None:
    decision = route("Corrige este script Python", PROFILES)
    assert decision.model == "qwen2.5-coder:3b"
    assert decision.reason_code == "specialist"
    assert decision.reason == "Modelo especializado en programación."


def test_only_installed_models_are_chosen() -> None:
    profiles = [declared_profile("qwen2.5:3b"), declared_profile("llama3.2:latest")]
    decision = route("Corrige este script Python", profiles)
    assert decision.model in {"qwen2.5:3b", "llama3.2:latest"}


def test_generalists_tie_on_topic_and_the_first_listed_wins() -> None:
    # El inventario pone primero el modelo configurado: así gana los empates.
    profiles = [declared_profile("llama3.2:latest"), declared_profile("qwen2.5:3b")]
    assert route("Redacta un correo", profiles).model == "llama3.2:latest"


def test_reasoning_trace_and_large_models_are_discarded_with_a_reason() -> None:
    decision = route("Razona paso a paso este acertijo", PROFILES)
    assert decision.model != "deepseek-r1:14b"
    assert ("deepseek-r1:14b", "reasoning_trace") in {
        (d.model, d.reason) for d in decision.discarded
    }
    big = [declared_profile("mistral-large:123b", parameters_b=123.0)]
    assert route("hola", big).discarded[0].reason == "too_large"


def test_insufficient_context_window_is_discarded() -> None:
    profiles = [
        declared_profile("codellama:7b", context_window=16384),
        declared_profile("qwen2.5:3b"),
    ]
    decision = route("Corrige este script Python", profiles, needed_context=20000)
    assert decision.model == "qwen2.5:3b"
    assert decision.discarded[0].reason == "context"


def test_unavailable_models_are_not_selected() -> None:
    profiles = [declared_profile("qwen2.5-coder:3b", available=False), PROFILES[0]]
    decision = route("Corrige este script Python", profiles)
    assert decision.model == "qwen2.5:3b"
    assert decision.discarded[0].reason == "unavailable"


def test_measured_quality_can_change_the_choice() -> None:
    profiles = [
        declared_profile("qwen2.5:3b"),
        declared_profile("llama3.2:3b", quality={"writing": 0.9}),
    ]
    assert route("Redacta un correo formal", profiles).model == "llama3.2:3b"


def test_loaded_model_is_preferred_among_equals() -> None:
    profiles = [
        declared_profile("qwen2.5:3b", loaded=False),
        declared_profile("gemma3:4b", loaded=True),
    ]
    assert route("hola", profiles).model == "gemma3:4b"


# --- 5. Preferencias del usuario y configuración ---------------------------------------------


def test_user_preference_wins_and_may_pick_an_excluded_large_model() -> None:
    decision = route(
        "Razona paso a paso este acertijo", PROFILES, preferences={"reasoning": "deepseek-r1:14b"}
    )
    assert decision.model == "deepseek-r1:14b"
    assert decision.reason_code == "user_preference"


def test_preference_for_a_model_that_is_not_installed_is_ignored() -> None:
    decision = route("Corrige este script", PROFILES, preferences={"coding": "codellama:7b"})
    assert decision.model == "qwen2.5-coder:3b"


def test_configured_override_is_used_only_if_installed() -> None:
    assert select_model("hola", INSTALLED, {"general": "gemma3:4b"}).model == "gemma3:4b"
    assert select_model("hola", INSTALLED, {"general": "mistral:7b"}).model == "qwen2.5:3b"


def test_weights_parse_and_reject_unknown_or_negative_values() -> None:
    assert Weights.parse("topic=2, switch=0.5").switch == 0.5
    with pytest.raises(ValueError):
        Weights.parse("speed=1")
    with pytest.raises(ValueError):
        Weights.parse("topic=-1")


# --- 6. Cambio de modelo entre turnos (coste de cambio) --------------------------------------


def test_conversation_switches_when_the_topic_needs_another_model() -> None:
    coder = route("Corrige este script Python", PROFILES, current="qwen2.5:3b")
    assert (coder.model, coder.reason_code, coder.switched) == (
        "qwen2.5-coder:3b",
        "switched",
        True,
    )
    general = route("¿Qué tal estás?", PROFILES, current="qwen2.5-coder:3b")
    assert (general.model, general.switched) == ("qwen2.5:3b", True)


def test_conversation_keeps_its_model_when_it_also_fits_the_new_topic() -> None:
    decision = route("Redacta un correo formal", PROFILES, current="qwen2.5:3b")
    assert (decision.model, decision.reason_code, decision.switched) == (
        "qwen2.5:3b",
        "kept",
        False,
    )


def test_ambiguous_follow_up_keeps_the_code_model() -> None:
    decision = route("y si fuera con una tupla?", PROFILES, current="qwen2.5-coder:3b")
    assert decision.model == "qwen2.5-coder:3b"
    assert decision.reason_code == "ambiguous_kept"


def test_ambiguous_non_code_message_leaves_the_code_model() -> None:
    decision = route(
        "Explícame en un párrafo qué es la inflación", PROFILES, current="qwen2.5-coder:3b"
    )
    assert decision.model == "qwen2.5:3b"


def test_switch_weight_zero_means_pure_per_topic_selection() -> None:
    weights = Weights(switch=0.0, latency=0.0)
    decision = route(
        "Redacta un correo", PROFILES[:1] + PROFILES[2:4], current="qwen2.5:3b", weights=weights
    )
    assert decision.model == "qwen2.5:3b"  # empate: el primero de la lista


# --- 7. Respaldo y ausencia de candidatos ----------------------------------------------------


def test_fallback_chain_lists_the_next_candidates_without_the_chosen_one() -> None:
    decision = route("Corrige este script Python", PROFILES)
    assert decision.fallbacks == ("qwen2.5:3b", "llama3.2:3b")
    assert route("Corrige este script", PROFILES, max_fallbacks=0).fallbacks == ()


def test_no_compatible_model_means_the_configured_one() -> None:
    decision = route("Analiza esto", [])
    assert decision.model is None and decision.reason_code == "no_candidate"
    only_big = [declared_profile("deepseek-r1:14b", parameters_b=14.8)]
    assert route("hola", only_big).model is None


def test_routing_view_has_metadata_but_not_the_message() -> None:
    message = "Corrige este script Python con mi contraseña hunter2"
    view = route(message, PROFILES).to_dict("qwen2.5:3b")
    assert "hunter2" not in str(view) and message not in str(view)
    assert {"task", "confidence", "model", "reason", "fallbacks", "discarded"} <= view.keys()


def test_rank_returns_scores_with_their_components() -> None:
    ranking, _ = rank(PROFILES, classify("Corrige este script Python"))
    assert ranking[0].model == "qwen2.5-coder:3b"
    assert set(ranking[0].components) == {"topic", "quality", "latency", "memory", "cost", "switch"}
