"""Lectura de una oferta de empleo desde su enlace (ADR-0038).

Una sola petición iniciada por el usuario, como abrir la página en el navegador: no rastrea, no
inicia sesión y no ejecuta JavaScript. Si la página no muestra la oferta así (muro de login,
contenido cargado por JS, bloqueo anti-bots), se dice y se pide pegar el texto.

Defensa SSRF (el backend no debe servir para leer la red interna: Ollama, Docker, el router):
- Solo http/https, puertos 80/443, sin credenciales en la URL.
- El nombre se resuelve y TODAS sus IP deben ser públicas (`is_global`).
- Tras conectar se comprueba la IP REAL del servidor (contra DNS rebinding) antes de leer nada.
- Redirecciones seguidas a mano (máx. 5), validando cada salto igual que el primero.
- Sin proxies del entorno, tiempo máximo y tamaño máximo; solo HTML o texto.

Extracción determinista (sin IA): primero el JobPosting de schema.org (JSON-LD) que publican
muchas webs de empleo; si no hay, el texto visible de la página.
"""

import asyncio
import html
import ipaddress
import json
import re
import socket
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx

MAX_REDIRECTS = 5
MIN_TEXT = 300  # por debajo, la página no contiene la oferta (login, JS, bloqueo)
USER_AGENT = "Mozilla/5.0 (compatible; NEXARO-Empleo/1.0; lectura puntual iniciada por el usuario)"
_ALLOWED_TYPES = ("text/html", "application/xhtml+xml", "text/plain")
INTERNAL_MESSAGE = "Ese enlace apunta a una dirección interna: no se puede leer"
BLOCKED_MESSAGE = (
    "La web no deja leer la oferta sin iniciar sesión o bloquea lecturas automáticas: "
    "pega el texto de la oferta"
)
# Páginas de verificación antibots (CAPTCHA, «comprobando tu navegador»). Se buscan en el HTML
# en minúsculas; solo cuentan si la página NO trae la oferta como JobPosting.
_CHALLENGE_MARKERS = (
    "captcha-delivery.com",
    "challenges.cloudflare.com",
    "cf-chl-",
    "g-recaptcha",
    "hcaptcha.com",
    "geo.captcha",
    "px-captcha",
    "distil_r_captcha",
    "<title>just a moment",
    "attention required! | cloudflare",
)


class OfferFetchError(Exception):
    """Mensaje apto para el usuario. `code`: causa estable para la interfaz."""

    def __init__(self, message: str, code: str = "url_unreadable") -> None:
        super().__init__(message)
        self.code = code


@dataclass
class FetchedOffer:
    url: str  # la final, tras redirecciones
    text: str
    fields: dict[str, Any] = field(default_factory=dict)
    method: str = "page_text"  # «jobposting» | «page_text»
    truncated: bool = False


# ---------------------------------------------------------------------------- red


def _public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def check_url(url: str) -> tuple[str, int]:
    """(host, puerto) de una URL admisible; si no, OfferFetchError."""
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https"):
        raise OfferFetchError("El enlace debe empezar por http:// o https://", "url_invalid")
    if parts.username or parts.password:
        raise OfferFetchError("El enlace no puede llevar usuario ni contraseña", "url_invalid")
    host = (parts.hostname or "").rstrip(".")
    if not host:
        raise OfferFetchError("El enlace no tiene dominio", "url_invalid")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        raise OfferFetchError("Puerto no válido", "url_invalid") from None
    if port not in (80, 443):
        raise OfferFetchError(
            "Solo se admiten enlaces web normales (puertos 80 y 443)", "url_invalid"
        )
    try:
        literal = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        literal = None
    if literal is not None and not _public(str(literal)):
        raise OfferFetchError(INTERNAL_MESSAGE, "url_forbidden")
    if host.lower() == "localhost" or host.lower().endswith((".local", ".internal", ".localhost")):
        raise OfferFetchError(INTERNAL_MESSAGE, "url_forbidden")
    return host, port


async def _resolve_public(host: str, port: int) -> None:
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise OfferFetchError("No se encuentra ese dominio", "url_unreachable") from None
    addresses = {str(info[4][0]) for info in infos}
    if not addresses or not all(_public(a) for a in addresses):
        raise OfferFetchError(INTERNAL_MESSAGE, "url_forbidden")


def _check_peer(response: httpx.Response) -> None:
    """IP real a la que se ha conectado. Sin ella no se lee nada (no se confía a ciegas)."""
    stream = response.extensions.get("network_stream")
    peer = stream.get_extra_info("server_addr") if stream is not None else None
    if not peer or not _public(str(peer[0])):
        raise OfferFetchError(INTERNAL_MESSAGE, "url_forbidden")


async def _read_limited(response: httpx.Response, limit: int) -> bytes:
    declared = response.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise OfferFetchError("La página es demasiado grande", "url_too_large")
    chunks, size = [], 0
    async for chunk in response.aiter_bytes():
        size += len(chunk)
        if size > limit:
            raise OfferFetchError("La página es demasiado grande", "url_too_large")
        chunks.append(chunk)
    return b"".join(chunks)


async def download(
    url: str,
    *,
    timeout: float,
    max_bytes: int,
    transport: httpx.AsyncBaseTransport | None = None,
    resolve: bool = True,
) -> tuple[str, str]:
    """(url final, HTML/texto). `transport`/`resolve`: solo para tests (sin red)."""
    current = url.strip()
    async with httpx.AsyncClient(
        timeout=timeout,
        follow_redirects=False,
        trust_env=False,  # sin proxies del entorno: la IP comprobada es la del servidor
        transport=transport,
        headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml,text/plain"},
    ) as client:
        for _ in range(MAX_REDIRECTS + 1):
            host, port = check_url(current)
            if resolve:
                await _resolve_public(host, port)
            try:
                async with client.stream("GET", current) as response:
                    _check_peer(response)
                    if response.is_redirect:
                        location = response.headers.get("location")
                        if not location:
                            raise OfferFetchError(
                                "La página redirige sin destino", "url_unreadable"
                            )
                        current = urljoin(current, location)
                        continue
                    if response.status_code in (401, 403, 429):
                        raise OfferFetchError(BLOCKED_MESSAGE, "url_blocked")
                    if response.status_code == 404:
                        raise OfferFetchError("La página no existe (404)", "url_not_found")
                    if response.status_code >= 400:
                        raise OfferFetchError(
                            f"La web respondió con un error ({response.status_code})",
                            "url_unreachable",
                        )
                    kind = response.headers.get("content-type", "").split(";")[0].strip().lower()
                    if kind not in _ALLOWED_TYPES:
                        raise OfferFetchError(
                            "El enlace no es una página web (HTML o texto)", "url_unreadable"
                        )
                    raw = await _read_limited(response, max_bytes)
                    encoding = response.charset_encoding or "utf-8"
                    try:
                        body = raw.decode(encoding, errors="replace")
                    except LookupError:
                        body = raw.decode("utf-8", errors="replace")
                    return current, body
            except httpx.TimeoutException:
                raise OfferFetchError(
                    "La web tarda demasiado en responder", "url_timeout"
                ) from None
            except httpx.HTTPError:
                raise OfferFetchError(
                    "No se ha podido conectar con esa web", "url_unreachable"
                ) from None
    raise OfferFetchError("Demasiadas redirecciones", "url_unreadable")


# ---------------------------------------------------------------------------- extracción

_SKIP = frozenset({"script", "style", "noscript", "template", "svg", "head", "iframe", "canvas"})
_CHROME = frozenset({"nav", "footer", "header", "aside", "form"})
_BLOCK = frozenset(
    {
        "p",
        "div",
        "section",
        "article",
        "main",
        "br",
        "li",
        "ul",
        "ol",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "tr",
        "table",
        "dd",
        "dt",
        "blockquote",
        "pre",
    }
)


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.jsonld: list[str] = []
        self._skip = 0
        self._chrome = 0
        self._in_jsonld = False
        self._buffer: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script" and (dict(attrs).get("type") or "").lower() == "application/ld+json":
            self._in_jsonld, self._buffer = True, []
            return
        if tag in _SKIP:
            self._skip += 1
        elif tag in _CHROME:
            self._chrome += 1
        if tag in _BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._in_jsonld:
            self.jsonld.append("".join(self._buffer))
            self._in_jsonld = False
            return
        if tag in _SKIP and self._skip:
            self._skip -= 1
        elif tag in _CHROME and self._chrome:
            self._chrome -= 1
        if tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_jsonld:
            self._buffer.append(data)
        elif not self._skip and not self._chrome:
            self.parts.append(data)


def _clean_text(text: str) -> str:
    lines = [" ".join(line.split()) for line in text.splitlines()]
    out = "\n".join(line for line in lines if line)
    return re.sub(r"\n{3,}", "\n\n", out).strip()


def html_to_text(markup: str) -> str:
    page = _Page()
    page.feed(markup)
    page.close()
    return _clean_text("".join(page.parts))


def _job_postings(blocks: list[str]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for child in node:
                walk(child)
        elif isinstance(node, dict):
            kind = node.get("@type")
            kinds = kind if isinstance(kind, list) else [kind]
            if "JobPosting" in kinds:
                found.append(node)
            for key in ("@graph", "mainEntity", "itemListElement"):
                if key in node:
                    walk(node[key])

    for block in blocks:
        try:
            walk(json.loads(block.strip()))
        except (ValueError, RecursionError):
            continue
    return found


def _text_of(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("name") or "")
    if isinstance(value, list):
        return ", ".join(t for t in (_text_of(v) for v in value) if t)
    return str(value or "")


def _location(posting: dict[str, Any]) -> str:
    places = posting.get("jobLocation")
    places = places if isinstance(places, list) else [places] if places else []
    names = []
    for place in places:
        address = place.get("address") if isinstance(place, dict) else None
        if isinstance(address, dict):
            name = ", ".join(
                str(address.get(k)) for k in ("addressLocality", "addressRegion") if address.get(k)
            )
            if name and name not in names:
                names.append(name)
        elif isinstance(address, str) and address not in names:
            names.append(address)
    return "; ".join(names)[:200]


def _salary(posting: dict[str, Any]) -> tuple[int, int] | None:
    """Solo EUR y anual: cualquier otra unidad o moneda no se convierte (no se adivina)."""
    salary = posting.get("baseSalary")
    if not isinstance(salary, dict) or str(salary.get("currency", "")).upper() != "EUR":
        return None
    value = salary.get("value")
    if isinstance(value, dict):
        if str(value.get("unitText", "")).upper() != "YEAR":
            return None
        low = value.get("minValue", value.get("value"))
        high = value.get("maxValue", low)
    else:
        return None
    if low is None or high is None:
        return None
    try:
        low_f, high_f = float(low), float(high)
    except (TypeError, ValueError):
        return None
    if not 5_000 <= low_f <= high_f <= 500_000:
        return None
    return round(low_f * 100), round(high_f * 100)


_WORKDAY = {"FULL_TIME": "Jornada completa", "PART_TIME": "Jornada parcial"}
_CONTRACT = {
    "TEMPORARY": "Temporal",
    "CONTRACTOR": "Autónomo / por proyecto",
    "INTERN": "Prácticas",
    "PER_DIEM": "Por días",
}


def _from_posting(posting: dict[str, Any]) -> tuple[dict[str, Any], str]:
    fields: dict[str, Any] = {}
    title = " ".join(str(posting.get("title") or "").split())[:200]
    company = _text_of(posting.get("hiringOrganization"))[:200]
    location = _location(posting)
    if title:
        fields["title"] = title
    if company:
        fields["company"] = company
    if location:
        fields["location"] = location
    if str(posting.get("jobLocationType", "")).upper() == "TELECOMMUTE":
        fields["modality"] = "remote"
    types = posting.get("employmentType")
    types = [str(t).upper() for t in (types if isinstance(types, list) else [types]) if t]
    workday = [_WORKDAY[t] for t in types if t in _WORKDAY]
    contract = [_CONTRACT[t] for t in types if t in _CONTRACT]
    if workday:
        fields["workday"] = workday[0]
    if contract:
        fields["contract_type"] = contract[0]
    salary = _salary(posting)
    if salary:
        fields["salary_min_cents"], fields["salary_max_cents"] = salary
    description = html.unescape(str(posting.get("description") or ""))
    body = html_to_text(description) if "<" in description else _clean_text(description)
    header = "\n".join(
        line
        for line in (
            title,
            company and f"Empresa: {company}",
            location and f"Ubicación: {location}",
        )
        if line
    )
    return fields, f"{header}\n\n{body}".strip()


def is_challenge_page(markup: str) -> bool:
    lowered = markup.lower()
    return any(marker in lowered for marker in _CHALLENGE_MARKERS)


def extract_offer(url: str, markup: str, max_text: int) -> FetchedOffer:
    page = _Page()
    page.feed(markup)
    page.close()
    postings = _job_postings(page.jsonld)
    if postings:
        fields, text = _from_posting(postings[0])
        method = "jobposting"
    else:
        if is_challenge_page(markup):
            raise OfferFetchError(
                "La web muestra una verificación antibots (CAPTCHA) en lugar de la oferta: "
                "pega el texto de la oferta",
                "url_captcha",
            )
        fields, text, method = {}, _clean_text("".join(page.parts)), "page_text"
    if not text.strip():
        raise OfferFetchError(
            "La página no contiene texto legible: pega el texto de la oferta", "url_empty"
        )
    if len(text) < MIN_TEXT:
        raise OfferFetchError(
            "La página no muestra la oferta sin iniciar sesión o la carga con JavaScript: "
            "pega el texto de la oferta",
            "url_empty",
        )
    truncated = len(text) > max_text
    return FetchedOffer(
        url=url, text=text[:max_text], fields=fields, method=method, truncated=truncated
    )


async def fetch_offer(
    url: str,
    *,
    timeout: float,
    max_bytes: int,
    max_text: int,
    transport: httpx.AsyncBaseTransport | None = None,
    resolve: bool = True,
) -> FetchedOffer:
    final_url, markup = await download(
        url, timeout=timeout, max_bytes=max_bytes, transport=transport, resolve=resolve
    )
    return extract_offer(final_url, markup, max_text)
