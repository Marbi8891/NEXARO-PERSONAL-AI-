# NEXARO Enterprise Design System

## Positioning

NEXARO is an enterprise software platform for private AI infrastructure. Its visual identity should
communicate operational reliability, privacy, control and technical competence. It is designed for
organisations, IT teams and security-conscious users.

**Brand line:** Intelligence under your control.

**Product descriptor:** Private AI infrastructure for organisations.

## Logo

The primary lockup combines a geometric N monogram, the NEXARO wordmark and the descriptor
INTELLIGENCE PLATFORM. Use `frontend/icons/symbol.svg` as the canonical mark.

The mark uses a square-cornered deep-navy field, a white N and a restrained steel-blue signal detail.
Do not add gradients, glow, shadows, decorative circuit patterns or rounded app-store styling.
Preserve proportions and clear space equal to at least one quarter of the mark width.

## Corporate palette (NEXARO Studio)

Charcoal surfaces, neutral greys and a lime accent. `frontend/css/tokens.css` is the only file that
defines colours, in two layers:

1. **Primitives** with descriptive names (`--carbon-950`, `--gray-150`, `--lime-400`…).
2. **Semantic tokens** used by components (`--bg`, `--panel`, `--text`, `--accent`…), built with
   `light-dark()` from the primitives.

| Token | Light | Dark | Purpose |
|---|---|---|---|
| `--bg` | `#f6f7f2` | `#0b100f` | Workspace |
| `--panel` | `#ffffff` | `#111917` | Cards and primary surfaces |
| `--panel-2` | `#edf1e9` | `#17221e` | Secondary surfaces |
| `--text` | `#1a241d` | `#f0f5ed` | Primary text |
| `--muted` | `#5f6c61` | `#8e9d93` | Secondary text |
| `--primary` | `#c8fa68` | `#c8fa68` | Primary action (lime, dark text on top) |
| `--accent` | `#557b2c` | `#c8fa68` | Links, eyebrows, emphasis (AA on `--bg`/`--panel`) |
| `--sidebar` | `#0d1411` | `#0d1411` | Navigation shell (charcoal in both themes) |

`tests/unit/test_design_tokens.py` resolves `var()` and `light-dark()` and enforces WCAG 2.1 AA for
every text/background pair in both themes, and fails if any other stylesheet hardcodes a colour.
State colours communicate status only. Module colours are muted, reserved for small identifiers and
never used as large decorative blocks.

