"""Afirmaciones del modelo sobre su propio código («todos los tests pasan», «lo he probado»).
Sin una ejecución real que las respalde no valen nada; si la ejecución falló, son falsas."""

import re

from code_validation.schemas import ExecutionResult, Issue

_CLAIM = re.compile(
    r"todos\s+los\s+(?:tests|casos|pruebas)\s+(?:pasan|han\s+pasado|se\s+superan|est[aá]n\s+en\s+verde)"
    r"|(?:los\s+)?(?:tests|pruebas)\s+(?:pasan|han\s+pasado|superad[oa]s|en\s+verde)"
    r"|(?:he|hemos)\s+(?:ejecutado|probado|verificado|comprobado|testeado)"
    r"|(?:est[aá]|ha\s+sido)\s+(?:probado|verificado|testeado)"
    r"|funciona\s+(?:correctamente|perfectamente|sin\s+errores)"
    r"|c[oó]digo\s+(?:verificado|probado)"
    r"|all\s+(?:the\s+)?tests\s+pass(?:ed)?|tests?\s+(?:passed|are\s+passing)"
    r"|i\s+(?:have\s+)?(?:ran|run|tested|verified)\b|works\s+(?:correctly|perfectly)"
    r"|100\s*%\s+(?:de\s+)?(?:cobertura|coverage)",
    re.IGNORECASE,
)


def check_claims(prose: str, execution: ExecutionResult | None) -> list[Issue]:
    if execution is not None and execution.succeeded:
        return []
    issues = []
    for match in dict.fromkeys(m.group(0) for m in _CLAIM.finditer(prose)):
        if execution is None:
            issues.append(
                Issue(
                    "unverified_claim",
                    f"El modelo afirma «{match}» sin una ejecución que lo demuestre",
                    "warning",
                )
            )
        else:
            issues.append(
                Issue("false_claim", f"El modelo afirma «{match}» y la ejecución real falló")
            )
    return issues
