"""Lectura de ofertas por enlace (ADR-0038): defensa SSRF, redirecciones, límites y extracción
determinista (JobPosting de schema.org o texto visible). Sin red: transporte simulado que
declara la IP del servidor «conectado»."""

import asyncio
import gzip
import json
import time
import zlib
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from products.career.fetch import (
    OfferFetchError,
    check_url,
    download,
    extract_offer,
    fetch_offer,
    html_to_text,
)

PUBLIC = ("93.184.216.34", 443)
BODY = "Funciones: atención al cliente, facturación de proveedores y archivo. " * 8


class Peer:
    def __init__(self, address: tuple[str, int]) -> None:
        self.address = address

    def get_extra_info(self, name: str) -> Any:
        return self.address if name == "server_addr" else None


def transport(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


class Wire(httpx.AsyncByteStream):
    """Cuerpo que llega por la red en fragmentos (como un servidor real: sin leer de antemano)."""

    def __init__(self, body: bytes, chunk: int = 4096) -> None:
        self.body, self.chunk = body, chunk

    async def __aiter__(self):  # type: ignore[override]
        for start in range(0, len(self.body), self.chunk):
            yield self.body[start : start + self.chunk]


def page(
    markup: str | bytes,
    *,
    peer: tuple[str, int] = PUBLIC,
    status: int = 200,
    **headers: str,
) -> httpx.Response:
    body = markup.encode() if isinstance(markup, str) else markup
    return httpx.Response(
        status,
        stream=Wire(body),
        headers={"content-type": "text/html; charset=utf-8", **headers},
        extensions={"network_stream": Peer(peer)},
    )


def run(url: str, handler: Callable[[httpx.Request], httpx.Response], **kw: Any) -> Any:
    return asyncio.run(
        fetch_offer(
            url,
            timeout=5,
            max_bytes=kw.pop("max_bytes", 1_000_000),
            max_text=kw.pop("max_text", 60_000),
            transport=transport(handler),
            resolve=False,
            **kw,
        )
    )


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com/x",
        "http://user:pw@example.com/",
        "http://example.com:8080/",
        "http://127.0.0.1/",
        "http://10.0.0.5/",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",  # metadatos de nube
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://localhost/",
        "http://ollama.local/",
        "http://host.docker.internal/",
    ],
)
def test_internal_or_odd_urls_are_rejected(url: str) -> None:
    with pytest.raises(OfferFetchError):
        check_url(url)


def test_public_url_is_accepted() -> None:
    assert check_url("https://empleo.example.com/oferta/1") == ("empleo.example.com", 443)


def test_dns_rebinding_is_caught_by_the_connected_peer() -> None:
    """El nombre parece público, pero la conexión real acaba en una IP interna."""
    with pytest.raises(OfferFetchError, match="interna"):
        run(
            "https://empleo.example.com/o",
            lambda r: page(f"<p>{BODY}</p>", peer=("127.0.0.1", 443)),
        )


def test_missing_peer_information_is_not_trusted() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<p>x</p>", headers={"content-type": "text/html"})

    with pytest.raises(OfferFetchError, match="interna"):
        run("https://empleo.example.com/o", handler)


def test_redirects_are_followed_and_each_hop_is_checked() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/corto":
            return page("", status=302, location="/oferta/42")
        return page(f"<main><h1>Administrativo</h1><p>{BODY}</p></main>")

    result = run("https://empleo.example.com/corto", handler)
    assert result.url == "https://empleo.example.com/oferta/42"

    def to_internal(request: httpx.Request) -> httpx.Response:
        return page("", status=301, location="http://169.254.169.254/latest/meta-data/")

    with pytest.raises(OfferFetchError, match="interna"):
        run("https://empleo.example.com/x", to_internal)

    def loop(request: httpx.Request) -> httpx.Response:
        return page("", status=302, location=str(request.url))

    with pytest.raises(OfferFetchError, match="redirecciones"):
        run("https://empleo.example.com/x", loop)


def test_limits_and_errors() -> None:
    big = lambda r: page("<p>" + "a" * 5000 + "</p>")  # noqa: E731
    with pytest.raises(OfferFetchError, match="grande"):
        run("https://e.example.com/", big, max_bytes=1000)
    with pytest.raises(OfferFetchError, match="iniciar sesión"):
        run("https://e.example.com/", lambda r: page("no", status=403))
    with pytest.raises(OfferFetchError, match="404"):
        run("https://e.example.com/", lambda r: page("no", status=404))
    pdf = lambda r: page("%PDF", **{"content-type": "application/pdf"})  # noqa: E731
    with pytest.raises(OfferFetchError, match="página web"):
        run("https://e.example.com/", pdf)
    login_wall = lambda r: page("<p>Inicia sesión para ver esta oferta</p>")  # noqa: E731
    with pytest.raises(OfferFetchError, match="pega el texto"):
        run("https://e.example.com/", login_wall)


def test_jobposting_fields_are_extracted_without_ai() -> None:
    posting = {
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "Organization", "name": "Otra"},
            {
                "@type": "JobPosting",
                "title": "Auxiliar administrativo/a",
                "hiringOrganization": {"@type": "Organization", "name": "Acme Logística"},
                "jobLocation": {
                    "@type": "Place",
                    "address": {"addressLocality": "Getafe", "addressRegion": "Madrid"},
                },
                "employmentType": ["FULL_TIME", "TEMPORARY"],
                "baseSalary": {
                    "@type": "MonetaryAmount",
                    "currency": "EUR",
                    "value": {"minValue": 18000, "maxValue": 21000, "unitText": "YEAR"},
                },
                "description": "&lt;p&gt;"
                + BODY
                + "&lt;/p&gt;&lt;script&gt;alert(1)&lt;/script&gt;",
            },
        ],
    }
    markup = (
        f'<html><head><script type="application/ld+json">{json.dumps(posting)}</script></head>'
        "<body><nav>Menú</nav></body></html>"
    )
    offer = extract_offer("https://e.example.com/o", markup, 60_000)
    assert offer.method == "jobposting"
    assert offer.fields == {
        "title": "Auxiliar administrativo/a",
        "company": "Acme Logística",
        "location": "Getafe, Madrid",
        "workday": "Jornada completa",
        "contract_type": "Temporal",
        "salary_min_cents": 1_800_000,
        "salary_max_cents": 2_100_000,
    }
    assert offer.text.startswith("Auxiliar administrativo/a\nEmpresa: Acme Logística")
    assert "alert(1)" not in offer.text and "<p>" not in offer.text


def test_salary_in_other_units_is_not_converted() -> None:
    posting = {
        "@type": "JobPosting",
        "title": "X",
        "description": BODY,
        "baseSalary": {"currency": "EUR", "value": {"value": 1500, "unitText": "MONTH"}},
    }
    markup = f'<script type="application/ld+json">{json.dumps(posting)}</script>'
    assert "salary_min_cents" not in extract_offer("https://e.example.com", markup, 60_000).fields


def test_page_text_fallback_skips_chrome_and_scripts() -> None:
    markup = (
        "<html><head><title>t</title><style>p{}</style></head><body>"
        "<header>Cabecera</header><nav>Menú</nav><script>var secreto=1</script>"
        f"<main><h1>Administrativo</h1><p>{BODY}</p><ul><li>Excel</li><li>Inglés</li></ul></main>"
        "<footer>Pie</footer></body></html>"
    )
    offer = extract_offer("https://e.example.com", markup, 60_000)
    assert offer.method == "page_text" and offer.fields == {}
    assert offer.text.startswith("Administrativo\n")
    assert "Excel\nInglés" in offer.text
    for noise in ("Cabecera", "Menú", "secreto", "Pie", "p{}"):
        assert noise not in offer.text
    cut = extract_offer("https://e.example.com", markup, 400)
    assert cut.truncated and len(cut.text) == 400


def test_html_to_text_decodes_entities() -> None:
    assert html_to_text("<p>Gesti&oacute;n &amp; archivo</p>") == "Gestión & archivo"


def test_names_resolving_to_internal_addresses_are_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import socket

    from products.career import fetch

    def fake_getaddrinfo(host: str, port: int, *args: Any, **kwargs: Any) -> list[Any]:
        address = "10.1.2.3" if host == "trampa.example.com" else "93.184.216.34"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    with pytest.raises(OfferFetchError, match="interna"):
        asyncio.run(fetch._resolve_public("trampa.example.com", 443))
    asyncio.run(fetch._resolve_public("empleo.example.com", 443))  # pública: no lanza


# ---------------------------------------------------------------- causas para la interfaz


def _code(url: str, handler: Callable[[httpx.Request], httpx.Response], **kw: Any) -> str:
    with pytest.raises(OfferFetchError) as caught:
        run(url, handler, **kw)
    return caught.value.code


def test_each_failure_has_a_stable_code() -> None:
    url = "https://e.example.com/o"
    assert _code(url, lambda r: page("no", status=403)) == "url_blocked"
    assert _code(url, lambda r: page("no", status=429)) == "url_blocked"
    assert _code(url, lambda r: page("no", status=404)) == "url_not_found"
    assert _code(url, lambda r: page("no", status=500)) == "url_unreachable"
    assert _code(url, lambda r: page("<p>x</p>" * 3000), max_bytes=1000) == "url_too_large"
    assert _code(url, lambda r: page(f"<p>{BODY}</p>", peer=("10.0.0.1", 443))) == "url_forbidden"

    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("t")

    def refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("c")

    assert _code(url, timeout) == "url_timeout"
    assert _code(url, refused) == "url_unreachable"
    with pytest.raises(OfferFetchError) as caught:
        check_url("http://169.254.169.254/")
    assert caught.value.code == "url_forbidden"
    with pytest.raises(OfferFetchError) as caught:
        check_url("ftp://e.example.com/")
    assert caught.value.code == "url_invalid"


@pytest.mark.parametrize(
    "markup",
    [
        "<html><head><title>Just a moment...</title></head><body>Checking</body></html>",
        '<script src="https://geo.captcha-delivery.com/captcha/?initialCid=x"></script>',
        '<div class="g-recaptcha" data-sitekey="k"></div><p>Verifica que eres humano</p>',
        '<iframe src="https://challenges.cloudflare.com/turnstile"></iframe>',
        '<script src="https://hcaptcha.com/1/api.js"></script>',
    ],
)
def test_captcha_pages_are_reported_as_such(markup: str) -> None:
    padded = markup + f"<p>{BODY}</p>"  # aunque haya texto de sobra, no es la oferta
    with pytest.raises(OfferFetchError, match="CAPTCHA") as caught:
        extract_offer("https://e.example.com/o", padded, 60_000)
    assert caught.value.code == "url_captcha"


def test_jobposting_wins_over_a_captcha_widget_on_the_same_page() -> None:
    posting = {
        "@type": "JobPosting",
        "title": "Administrativo",
        "description": BODY,
        "hiringOrganization": {"name": "ACME"},
    }
    markup = (
        f'<script type="application/ld+json">{json.dumps(posting)}</script>'
        '<div class="g-recaptcha"></div>'
    )
    offer = extract_offer("https://e.example.com/o", markup, 60_000)
    assert offer.method == "jobposting" and offer.fields["title"] == "Administrativo"


def test_empty_page_text_is_reported() -> None:
    with pytest.raises(OfferFetchError) as caught:
        extract_offer(
            "https://e.example.com/o", "<html><body><script>x</script></body></html>", 1000
        )
    assert caught.value.code == "url_empty"


# ------------------------------------------------- revisión de seguridad (CodeRabbit, PR #47)


def test_connection_goes_to_the_checked_ip_with_tls_name_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DNS rebinding: httpx no vuelve a resolver el nombre; se conecta a la IP ya comprobada,
    con Host y SNI del nombre (el certificado se valida contra él)."""
    import socket

    def fake_getaddrinfo(host: str, port: int, *args: Any, **kwargs: Any) -> list[Any]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/corto":
            return page("", status=302, location="https://otra.example.com:443/oferta")
        return page(f"<main><p>{BODY}</p></main>")

    final_url, _ = asyncio.run(
        download(
            "https://empleo.example.com/corto",
            timeout=5,
            max_bytes=1_000_000,
            transport=transport(handler),
        )
    )
    assert final_url == "https://otra.example.com:443/oferta"
    assert [r.url.host for r in seen] == ["93.184.216.34", "93.184.216.34"]
    assert [r.headers["host"] for r in seen] == ["empleo.example.com", "otra.example.com:443"]
    assert [r.extensions["sni_hostname"] for r in seen] == [
        "empleo.example.com",
        "otra.example.com",
    ]


def test_rebinding_to_an_internal_ip_sends_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    import socket

    def fake_getaddrinfo(host: str, port: int, *args: Any, **kwargs: Any) -> list[Any]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    sent: list[httpx.Request] = []
    with pytest.raises(OfferFetchError, match="interna"):
        asyncio.run(
            download(
                "https://empleo.example.com/o",
                timeout=5,
                max_bytes=1_000_000,
                transport=transport(lambda r: sent.append(r) or page("x")),
            )
        )
    assert sent == []  # ni un byte al servicio interno


def test_compressed_body_is_limited_after_decompression() -> None:
    bomb = gzip.compress(b"a" * 5_000_000)  # ~5 KB en la red, 5 MB descomprimido
    assert len(bomb) < 10_000
    with pytest.raises(OfferFetchError, match="grande"):
        run("https://e.example.com/", lambda r: page(bomb, **{"content-encoding": "gzip"}))

    fine = gzip.compress(f"<main><p>{BODY}</p></main>".encode())
    offer = run("https://e.example.com/", lambda r: page(fine, **{"content-encoding": "gzip"}))
    assert "facturación" in offer.text
    deflated = zlib.compress(f"<main><p>{BODY}</p></main>".encode())
    offer = run(
        "https://e.example.com/", lambda r: page(deflated, **{"content-encoding": "deflate"})
    )
    assert "facturación" in offer.text

    with pytest.raises(OfferFetchError, match=r"^La web usa una compresión no admitida$"):
        run("https://e.example.com/", lambda r: page(b"x", **{"content-encoding": "br"}))
    with pytest.raises(OfferFetchError, match="dañada"):
        run("https://e.example.com/", lambda r: page(b"no-gzip", **{"content-encoding": "gzip"}))


def test_only_bounded_encodings_are_requested() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(request.headers)
        return page(f"<p>{BODY}</p>")

    run("https://e.example.com/", handler)
    assert seen["accept-encoding"] == "gzip, deflate"


def test_one_deadline_covers_a_slow_trickle() -> None:
    """Cada fragmento llega antes del tiempo de httpx, pero el total lo supera."""

    class Trickle(httpx.AsyncByteStream):
        async def __aiter__(self):  # type: ignore[override]
            for _ in range(100):
                await asyncio.sleep(0.05)
                yield b"<p>poco a poco</p>"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            stream=Trickle(),
            headers={"content-type": "text/html"},
            extensions={"network_stream": Peer(PUBLIC)},
        )

    started = time.perf_counter()
    with pytest.raises(OfferFetchError, match="tarda demasiado"):
        asyncio.run(
            fetch_offer(
                "https://e.example.com/",
                timeout=0.3,
                max_bytes=1_000_000,
                max_text=60_000,
                transport=transport(handler),
                resolve=False,
            )
        )
    assert time.perf_counter() - started < 2


# Página real que InfoJobs devuelve a una lectura sin navegador (30-11-2026): 200, sin CAPTCHA
# reconocible y con texto suficiente; antes se guardaba como si fuera la oferta.
INFOJOBS_WALL = """<html><head><title>InfoJobs</title></head><body><main>
<h1>Algo no ha ido bien</h1>
<ul>
<li>Comprueba que JavaScript esté habilitado en tu navegador.</li>
<li>Verifica que no tengas ningún plugin que pueda impedir la carga de JavaScript.</li>
<li>Asegúrate de que no redirijas tu tráfico a través de un proxy.</li>
<li>Habilita las cookies y JavaScript antes de recargar la página.</li>
</ul>
<p>Si el problema persiste, ponte en contacto con nuestro servicio de atención al cliente.</p>
</main></body></html>"""


@pytest.mark.parametrize(
    "markup",
    [
        INFOJOBS_WALL,
        "<main><p>Please enable JavaScript and cookies to continue. "
        + "We need to make sure you are not a robot. " * 6
        + "</p></main>",
        "<main><p>Checking your browser before accessing the site. " * 8 + "</p></main>",
        "<main><p>Hemos detectado tráfico inusual desde tu red. " * 8 + "</p></main>",
    ],
)
def test_javascript_or_robot_walls_are_not_taken_as_offers(markup: str) -> None:
    with pytest.raises(OfferFetchError, match="pega el texto") as caught:
        extract_offer("https://www.infojobs.net/madrid/x/of-i1", markup, 60_000)
    assert caught.value.code == "url_js_required"


@pytest.mark.parametrize(
    "body",
    [
        "Desarrollador/a web. Requisitos: JavaScript, React y Node. Habilidades de comunicación. ",
        "Técnico/a de soporte: activar cuentas, revisar cookies de sesión y navegadores. ",
        "Auxiliar administrativo. Valorable experiencia con JavaScript para automatizar hojas. ",
    ],
)
def test_offers_that_mention_javascript_are_still_read(body: str) -> None:
    offer = extract_offer("https://e.example.com/o", f"<main><p>{body * 8}</p></main>", 60_000)
    assert offer.method == "page_text" and body.split(".")[0] in offer.text


def test_a_long_real_offer_with_a_cookie_banner_is_still_read() -> None:
    markup = (
        f"<main><p>{BODY * 6}</p><p>Habilita las cookies para una mejor experiencia.</p></main>"
    )
    assert "facturación" in extract_offer("https://e.example.com/o", markup, 60_000).text
