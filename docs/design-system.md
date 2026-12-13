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
| `--bg` | `#ffffff` | `#181a18` | Workspace |
| `--panel` | `#ffffff` | `#181a18` | Cards and primary surfaces |
| `--panel-2` | `#f4f4f1` | `#222521` | Secondary surfaces |
| `--text` | `#1d1f1c` | `#ededea` | Primary text |
| `--muted` | `#5c615a` | `#a2a8a0` | Secondary text |
| `--primary` | `#c4e46c` | `#c4e46c` | Primary action (lime, dark text on top) |
| `--accent` | `#4d6f25` | `#c4e46c` | Links, eyebrows, emphasis (AA on `--bg`/`--panel`) |
| `--sidebar` | `#f7f7f5` | `#141614` | Navigation shell (follows the theme) |

`tests/unit/test_design_tokens.py` resolves `var()` and `light-dark()` and enforces WCAG 2.1 AA for
every text/background pair in both themes, and fails if any other stylesheet hardcodes a colour.
State colours communicate status only. Module colours are muted, reserved for small identifiers and
never used as large decorative blocks.

## Not a template

The workspace should read as a working tool, not as a generated landing page. Rules, enforced by
`tests/frontend/browser.mjs` where they can be measured:

- No all-caps labels above headings and no `text-transform: uppercase` anywhere visible.
- No metadata joined with middle dots (`A · B`); write `A, B` or use separate elements.
- Monospace only for technical values: model names, identifiers, code.
- Numbers are a row of values with dividers, not identical big-number cards.
- Charcoal is a neutral grey, not a green-tinted near-black. Lime only for the primary action and focus.
- Plain copy that says what is on the page. No "How can I help you?", no promotional taglines.
- Dates from the server are UTC; the interface shows them in the browser's local time.

## Minimal by default

- One title per page: the `h1` in the top bar. Views add one line of context and their actions, not a second heading.
- One surface. Page and cards share the background; areas are separated by 1px borders, without shadows.
- The sidebar follows the theme (very light grey in light mode, charcoal in dark mode). Navigation groups are separated by space, with no headings.
- Secondary controls appear when needed: copy appears on hover (always visible on touch screens); the agent and model hints appear only when they warn about something.

## Conversation first (ADR-0026)

- The chat is the home screen. Sidebar: new conversation, search, conversations grouped by date,
  Agents and Library; the account menu at the bottom holds settings and secondary modules.
- Messages: assistant replies are editorial text (no card); user messages are a discreet bubble.
  Reading width `--reading-max` (760px), 16px body, 1.7 line height.
- Composer: rounded (`--radius-xl`), very subtle elevation (`--shadow-composer`), auto-growing input,
  attach/tools, agent and a round send button in NEXARO green.
- Empty state: a time-of-day greeting and one line on what happens to the conversation; no
  promotional question.
- Light: warm white `#fbfaf8`, sidebar `#f4f3ef`. Dark: warm charcoal `#1c1d1b`, sidebar `#171816`.

## Typography and layout

Inter remains the main typeface. System monospace is used for code, IDs and technical values.
The layout uses compact spacing, a radius hierarchy of 4/6/10/14/24px (badges, controls, areas,
dialogs, composer), 1px borders and shadows only on floating layers (composer, menus, dialogs).
Avoid oversized promotional headings inside the operational application.

## NEXARO Studio 2.0 (ADR-0056)

Studio 2.0 evolves the same identity; it does not replace it. What changed:

- **One definition per rule.** The three historical refresh layers ("Enterprise UI refinement",
  "workspace refresh", Studio) were merged. Each stylesheet now has one job:
  `tokens.css` (values), `base.css` (reset, accessibility, `[hidden]` always hides),
  `layout.css` (sign-in, sidebar, top bar, page body), `components.css` (buttons, forms, tables,
  tabs, menus, pickers, dialogs, toasts, command palette, module page composition) and
  `studio.css` (conversation workspace and work modules). `code-workbench.css` keeps NEXARO CODE.
- **Token additions:** `--sunken`, `--border-strong`, `--surface-hover`, `--focus-ring`,
  `--fs-base`, font weights, line heights, `--space-7`, `--control-height-sm`, a z-index scale
  (`--z-sticky` to `--z-toast`), `--duration-fast`/`--duration` and `--content-wide`.
  `--content-max` is now the reading width of module pages (1200px), not the old 1440px.
- **Global search (Ctrl/Cmd + K).** `components/command-palette.js`: native `<dialog>`,
  combobox + listbox with `aria-activedescendant`. It lists actions, the conversations the
  sidebar already loaded and every module the user can open (`availableExperiences()`), ranked by
  name before description. No new API calls.
- **Execution metadata under each answer.** Model that answered, tokens, total time, generation
  speed and time to first token, only when the server reports them in the `done` event
  (`InferenceMetrics`). The router decision stays in its expandable detail.
- **Answering agent above the answer** when it is not the general assistant (live and when
  reopening a conversation, from the stored `agent`).
- **Agents page:** per-agent icons shared with the chat (`agent-meta.js`), the permission each tool
  needs, and "Usar en el chat", which starts a new conversation with that agent.
- **Data tables** (`components/table.js`): one frame with title and count, search and filters in
  the header and the footer inside; no pager for a single page. On phones every row becomes a card
  (`data-label` per cell). Row actions are secondary; lime stays for the page's primary action.
- **Organization and period selectors** are a compact line under the page header, not a card.
- **Sidebar:** "Nueva conversación" as the one bordered action, "Buscar" with its shortcut, a
  lime indicator on the active section; the history field is now a filter ("Filtrar
  conversaciones").

## Interface principles

1. Prefer neutral surfaces and clear information hierarchy.
2. Use lime sparingly: primary action and focus. No gradients or decorative shapes.
3. Keep status colours semantic and consistent.
4. Use real API data only; do not introduce decorative or simulated metrics.
5. Preserve keyboard navigation, reduced motion and WCAG AA contrast requirements.
6. The identity refresh does not change API contracts, routing, authentication, data model or deployment.

## Brand family

NEXARO is the master brand. Product names retain the same wordmark and symbol, with a descriptor and a restrained accent. Current naming and governance rules are documented in [Brand Architecture](brand-architecture.md). Future product identities must not imply functionality that has not shipped.

## Implementation

- Tokens: `frontend/css/tokens.css` (single source of colour, type, spacing, radius, shadow, motion and layout values)
- Shell: `frontend/css/layout.css`; components: `frontend/css/components.css`
- Workspace layer: `frontend/css/studio.css`, loaded last; uses semantic tokens only
- Icons: `frontend/js/components/icons.js` (inline SVG built with `createElementNS`, no `innerHTML`, CSP-safe)
- Symbol: `frontend/icons/symbol.svg`
- Wordmark lockup: `frontend/js/components/brand.js`
- Browser metadata: `frontend/index.html`
- PWA metadata: `frontend/manifest.webmanifest`

No new runtime dependencies or framework migration are introduced.


## Page composition

The authenticated workspace uses one page title (top bar), section headings and bordered areas.
The dashboard presents only API-backed account and platform metrics. Agent management separates the
built-in catalogue from personal agents; available tools are shown from the agent data returned by the
API. Responsive grids collapse to a single column on narrow viewports. These patterns are presentation
only and do not introduce new API capabilities.


## Reusable view patterns

Authenticated modules share the pageHeader component for a context line and page actions (the page title is the top bar `h1`). Documents, prompts, finance, organizations, developer, security, administration and profile views use the same surface, form, table, filter and responsive rules. The sign-in and access-request forms share the same account surface and focus treatment. These patterns are presentation-only: authorization, form behavior, API calls and data ownership remain enforced by the existing application.
