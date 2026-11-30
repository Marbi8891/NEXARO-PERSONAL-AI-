"""Encaje oferta ↔ perfil (ADR-0037). Determinista: mismas entradas, mismo resultado.

El modelo solo propone un veredicto por requisito con sus evidencias; el usuario lo revisa. La
puntuación la calcula este módulo, y la versión del algoritmo se guarda con cada análisis para que
un cambio de pesos no reinterprete análisis antiguos. Es una ESTIMACIÓN del sistema, no una medida.

Algoritmo v1:
- Requisitos: cumple = 1, parcial = 0,5, no cumple / sin datos = 0. Obligatorio pesa 2,
  valorable 1. Media ponderada por bloque (formación, experiencia, técnica, competencias,
  idiomas, otros) y global.
- Condiciones (modalidad, salario, vehículo, ubicación) calculadas con los datos estructurados de
  la oferta y del perfil; lo que la oferta no dice queda como «desconocido» y no puntúa.
- Global = 85 % requisitos + 15 % condiciones (solo requisitos si no hay condiciones conocidas).
- Topes: un obligatorio sin cumplir → máx. 69; tres o más → máx. 49; salario por debajo del
  mínimo → máx. 59; modalidad no aceptada o vehículo exigido sin tenerlo → máx. 39.
"""

import unicodedata
from typing import Any

ALGORITHM_VERSION = 1
VERDICTS = ("cumple", "parcial", "no_cumple", "sin_datos")
VALUE = {"cumple": 1.0, "parcial": 0.5, "no_cumple": 0.0, "sin_datos": 0.0}
WEIGHT = {"obligatorio": 2, "valorable": 1}
BLOCK = {
    "formacion": "education",
    "experiencia": "experience",
    "tecnica": "technical",
    "herramienta": "technical",
    "personal": "skills",
    "idioma": "language",
    "condicion": "other",
    "otro": "other",
}
TIERS = (
    (90, "excelente", "Excelente encaje"),
    (80, "muy_bueno", "Muy buen encaje"),
    (70, "bueno", "Buen encaje"),
    (60, "razonable", "Encaje razonable"),
    (40, "limitado", "Encaje limitado"),
    (0, "bajo", "Bajo encaje"),
)
_MODALITY = {"remote": "accepts_remote", "hybrid": "accepts_hybrid", "onsite": "accepts_onsite"}
_MODALITY_LABEL = {"remote": "teletrabajo", "hybrid": "híbrido", "onsite": "presencial"}


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _euros(cents: int) -> str:
    return f"{cents / 100:,.0f} €".replace(",", ".")


def conditions(offer: dict[str, Any], profile: dict[str, Any]) -> list[dict[str, str]]:
    """Criterios duros. `result`: ok | fail | warn | unknown."""
    found: list[dict[str, str]] = []

    modality = offer.get("modality")
    if modality in _MODALITY:
        accepted = bool(profile.get(_MODALITY[modality]))
        found.append(
            {
                "criterion": "modalidad",
                "result": "ok" if accepted else "fail",
                "detail": f"La oferta es {_MODALITY_LABEL[modality]}"
                + ("" if accepted else " y tu perfil no acepta esa modalidad"),
            }
        )
    else:
        found.append({"criterion": "modalidad", "result": "unknown", "detail": "No indicada"})

    minimum = profile.get("min_salary_cents")
    top = offer.get("salary_max_cents") or offer.get("salary_min_cents")
    if minimum is None or top is None:
        detail = "La oferta no indica salario" if top is None else "Sin salario mínimo en tu perfil"
        found.append({"criterion": "salario", "result": "unknown", "detail": detail})
    elif top < minimum:
        found.append(
            {
                "criterion": "salario",
                "result": "warn",
                "detail": (
                    f"Máximo de la oferta {_euros(top)} por debajo de tu mínimo {_euros(minimum)}"
                ),
            }
        )
    else:
        found.append(
            {
                "criterion": "salario",
                "result": "ok",
                "detail": f"Alcanza tu mínimo ({_euros(minimum)})",
            }
        )

    if offer.get("requires_vehicle"):
        has = profile.get("has_vehicle")
        if has is None:
            found.append(
                {
                    "criterion": "vehiculo",
                    "result": "unknown",
                    "detail": "Pide vehículo; tu perfil no lo indica",
                }
            )
        else:
            found.append(
                {
                    "criterion": "vehiculo",
                    "result": "ok" if has else "fail",
                    "detail": "Pide vehículo propio" + ("" if has else " y no tienes"),
                }
            )

    location, home = offer.get("location") or "", profile.get("location") or ""
    if modality == "remote":
        found.append({"criterion": "ubicacion", "result": "ok", "detail": "Teletrabajo"})
    elif location and home:
        same = any(
            len(t) > 3 and t in _fold(location) for t in _fold(home).replace(",", " ").split()
        )
        found.append(
            {
                "criterion": "ubicacion",
                "result": "ok" if same else "unknown",
                "detail": f"{location}" + ("" if same else ": comprueba el desplazamiento"),
            }
        )
    else:
        found.append({"criterion": "ubicacion", "result": "unknown", "detail": "No indicada"})
    return found


def tier(overall: int) -> tuple[str, str]:
    for floor, key, label in TIERS:
        if overall >= floor:
            return key, label
    return TIERS[-1][1], TIERS[-1][2]


def score(
    requirements: list[dict[str, Any]],
    verdicts: dict[int, dict[str, Any]],
    offer: dict[str, Any],
    profile: dict[str, Any],
) -> dict[str, Any]:
    """`requirements`: los de la oferta (position, importance, category, text). `verdicts`:
    position → {verdict, evidence, note}. Un requisito sin veredicto cuenta como «sin datos»."""
    totals: dict[str, list[float]] = {}
    entries = []
    for req in requirements:
        found = verdicts.get(req["position"], {})
        verdict = found.get("verdict", "sin_datos")
        weight = WEIGHT[req["importance"]]
        for block in ("requirements", BLOCK[req["category"]]):
            acc = totals.setdefault(block, [0.0, 0.0])
            acc[0] += VALUE[verdict] * weight
            acc[1] += weight
        entries.append(
            {
                "position": req["position"],
                "text": req["text"],
                "importance": req["importance"],
                "category": req["category"],
                "verdict": verdict,
                "evidence": sorted(found.get("evidence", [])),
                "note": found.get("note", ""),
            }
        )
    breakdown: dict[str, int | None] = {
        block: round(100 * acc[0] / acc[1]) if acc[1] else None
        for block, acc in (
            (b, totals.get(b, [0.0, 0.0]))
            for b in (
                "requirements",
                "education",
                "experience",
                "technical",
                "skills",
                "language",
                "other",
            )
        )
    }

    checks = conditions(offer, profile)
    known = [c for c in checks if c["result"] != "unknown"]
    if known:
        points = sum(1.0 if c["result"] == "ok" else 0.0 for c in known)
        breakdown["conditions"] = round(100 * points / len(known))
    else:
        breakdown["conditions"] = None

    req_score = breakdown["requirements"]
    if req_score is None:
        overall = breakdown["conditions"] or 0
    elif breakdown["conditions"] is None:
        overall = req_score
    else:
        overall = round(0.85 * req_score + 0.15 * breakdown["conditions"])

    reasons: list[str] = []
    missing = [
        e
        for e in entries
        if e["importance"] == "obligatorio" and e["verdict"] in ("no_cumple", "sin_datos")
    ]
    caps: list[tuple[int, str]] = []
    if len(missing) >= 3:
        caps.append((49, f"{len(missing)} requisitos obligatorios sin acreditar"))
    elif missing:
        caps.append((69, f"{len(missing)} requisito(s) obligatorio(s) sin acreditar"))
    hard_fail = [c for c in checks if c["result"] == "fail"]
    for check in hard_fail:
        caps.append((39, check["detail"]))
    for check in checks:
        if check["criterion"] == "salario" and check["result"] == "warn":
            caps.append((59, check["detail"]))
    for cap, reason in caps:
        if overall > cap:
            overall = cap
        reasons.append(reason)

    if hard_fail:
        recommendation = "no_priorizar"
    elif overall >= 80 and not missing:
        recommendation = "aplicar_ya"
    elif overall >= 60:
        recommendation = "aplicar_con_cv_adaptado"
    elif overall >= 40:
        recommendation = "aplicar_si_interes"
    else:
        recommendation = "no_priorizar"
    if not reasons:
        met = sum(1 for e in entries if e["verdict"] == "cumple")
        reasons.append(f"Cumples {met} de {len(entries)} requisitos sin bloqueos")

    key, label = tier(overall)
    return {
        "algorithm_version": ALGORITHM_VERSION,
        "overall": overall,
        "tier": key,
        "tier_label": label,
        "recommendation": recommendation,
        "reasons": reasons,
        "breakdown": breakdown,
        "conditions": checks,
        "requirements": entries,
    }


def summarize(entries: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Fortalezas, transferibles, carencias y riesgos a partir de los veredictos guardados."""
    return {
        "strengths": [e for e in entries if e["verdict"] == "cumple"],
        "transferable": [e for e in entries if e["verdict"] == "parcial"],
        "gaps": [e for e in entries if e["verdict"] in ("no_cumple", "sin_datos")],
        "risks": [
            e
            for e in entries
            if e["importance"] == "obligatorio" and e["verdict"] in ("no_cumple", "sin_datos")
        ],
    }
