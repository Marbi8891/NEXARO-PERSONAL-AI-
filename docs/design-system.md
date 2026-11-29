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
| `--bg` | `#f6f6f3` | `#181a18` | Workspace |
| `--panel` | `#ffffff` | `#1f221f` | Cards and primary surfaces |
| `--panel-2` | `#efefeb` | `#272a26` | Secondary surfaces |
| `--text` | `#1d1f1c` | `#ededea` | Primary text |
| `--muted` | `#5c615a` | `#a2a8a0` | Secondary text |
| `--primary` | `#c4e46c` | `#c4e46c` | Primary action (lime, dark text on top) |
| `--accent` | `#4d6f25` | `#c4e46c` | Links, eyebrows, emphasis (AA on `--bg`/`--panel`) |
| `--sidebar` | `#131513` | `#131513` | Navigation shell (charcoal in both themes) |

`tests/unit/test_design_tokens.py` resolves `var()` and `light-dark()` and enforces WCAG 2.1 AA for
every text/background pair in both themes, and fails if any other stylesheet hardcodes a colour.
State colours communicate status only. Module colours are muted, reserved for small identifiers and
never used as large decorative blocks.

