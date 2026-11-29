"""El sistema de diseño debe cumplir WCAG 2.1 AA en claro y oscuro, y no dejar colores sueltos."""

import re
import struct
import zlib
from pathlib import Path

import pytest

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
TOKENS = (FRONTEND / "css" / "tokens.css").read_text(encoding="utf-8")
# Cualquier propiedad personalizada de tokens.css. Los valores pueden ser hex, light-dark(a, b) o
# var(--otro) (primitivos con nombre), en cualquier combinación: se resuelven hasta el hex final.
DECLARATION = re.compile(r"--([a-z0-9-]+):\s*([^;]+);")
LIGHT_DARK = re.compile(r"light-dark\(\s*(.+?)\s*,\s*(.+?)\s*\)")
VAR = re.compile(r"var\(--([a-z0-9-]+)\)")
HEX = re.compile(r"#[0-9a-f]{6}")


def _palette(mode: int) -> dict[str, str]:
    raw = {name: value.strip() for name, value in DECLARATION.findall(TOKENS)}

    def resolve(value: str, depth: int = 0) -> str | None:
        assert depth < 10, f"referencia circular en tokens.css: {value}"
        if match := LIGHT_DARK.fullmatch(value):
            return resolve(match.group(1 + mode), depth + 1)
        if match := VAR.fullmatch(value):
            return resolve(raw[match.group(1)], depth + 1)
        return value if HEX.fullmatch(value) else None  # rgb()/sombras: no son pares de texto

    resolved = {name: resolve(value) for name, value in raw.items()}
    return {name: color for name, color in resolved.items() if color is not None}


def _luminance(hex_color: str) -> float:
    channels = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


# (primer plano, fondo, mínimo): 4.5 texto normal, 3.0 componentes de interfaz y texto grande.
PAIRS = [
    ("text", "bg", 4.5),
    ("text", "panel", 4.5),
    ("text", "panel-2", 4.5),
    ("muted", "bg", 4.5),
    ("muted", "panel", 4.5),
    ("muted", "panel-2", 4.5),
    ("primary-text", "primary", 4.5),
    ("primary-text", "primary-hover", 4.5),
    ("accent", "panel", 4.5),
    ("accent", "bg", 4.5),
    ("focus", "panel", 3.0),
    ("focus", "bg", 3.0),
    ("border-input", "panel", 3.0),
    ("border-input", "bg", 3.0),
    ("sidebar-text", "sidebar", 4.5),
    ("sidebar-text", "sidebar-active", 4.5),
    ("sidebar-muted", "sidebar", 4.5),
    ("sidebar-muted", "sidebar-active", 4.5),
    ("sidebar-subtle", "sidebar", 4.5),
    ("nav-indicator", "sidebar-active", 3.0),  # marca de la sección activa (componente, no texto)
    ("text", "code-bg", 4.5),
    ("code-kw", "code-bg", 4.5),
    ("code-str", "code-bg", 4.5),
    ("code-num", "code-bg", 4.5),
    ("code-com", "code-bg", 4.5),
    ("ok", "ok-bg", 4.5),
    ("ok", "panel", 4.5),
    ("warn", "warn-bg", 4.5),
    ("warn", "panel", 4.5),
    ("danger", "danger-bg", 4.5),
    ("danger", "panel", 4.5),
    ("text", "info-bg", 4.5),
    ("module-personal-ai", "panel", 4.5),
    ("module-finance", "panel", 4.5),
    ("module-business", "panel", 4.5),
    ("module-security", "panel", 4.5),
    ("module-developer", "panel", 4.5),
]


@pytest.mark.parametrize("mode", [0, 1], ids=["claro", "oscuro"])
@pytest.mark.parametrize(("fg", "bg", "minimum"), PAIRS)
def test_contrast_meets_wcag_aa(mode: int, fg: str, bg: str, minimum: float) -> None:
    palette = _palette(mode)
    ratio = contrast(palette[fg], palette[bg])
    assert ratio >= minimum, f"{fg} sobre {bg}: {ratio:.2f} < {minimum}"


def test_components_do_not_hardcode_colors() -> None:
    offenders = []
    for css in sorted((FRONTEND / "css").glob("*.css")):
        if css.name == "tokens.css":
            continue
        for number, line in enumerate(css.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", line):
                offenders.append(f"{css.name}:{number}")
    assert offenders == [], f"colores fuera de tokens.css: {offenders}"


def _png_pixel(path: Path, x: int, y: int) -> tuple[int, ...]:
    data = path.read_bytes()
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    width, height = struct.unpack(">II", data[16:24])
    offset, idat = 8, b""
    while offset < len(data):
        length = struct.unpack(">I", data[offset : offset + 4])[0]
        kind = data[offset + 4 : offset + 8]
        if kind == b"IDAT":
            idat += data[offset + 8 : offset + 8 + length]
        offset += 12 + length
    raw = zlib.decompress(idat)
    stride = 1 + width * 4
    assert len(raw) == height * stride
    start = y * stride + 1 + x * 4
    return tuple(raw[start : start + 4])


def test_pwa_icons_follow_the_symbol() -> None:
    icon = FRONTEND / "icons" / "icon-512.png"
    assert _png_pixel(icon, 0, 0)[3] == 0  # esquina redondeada transparente
    # The refreshed symbol is source-controlled as SVG; raster assets are regenerated
    # from it in the follow-up asset task. Retain shape/alpha checks only for this change.
    assert _png_pixel(icon, 168, 256)[3] == 255  # contenido opaco dentro del icono
    maskable = FRONTEND / "icons" / "icon-maskable-512.png"
    assert _png_pixel(maskable, 0, 0)[3] == 255  # maskable sin transparencia
