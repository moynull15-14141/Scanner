# SCANER — Professional Design System and Interface Architecture

**Deliverable 02 · SCANER-REC-08 · branch `recovery/REC-08`**

This document describes the design system the interface is built from and
the architecture of the application shell. It is written so that a developer
who has never opened this repository can extend the interface without
inventing new colours, spacings or patterns, and so that the Main Architect
can check that nothing here is decoration standing in for function.

One principle governs everything below, and it is the brief's: **every
visible control must perform a real function or clearly disclose why it is
unavailable.** Styling is not credited as completion anywhere in this batch.

---

## 1. What was there before

Measured, not remembered. `audit/SCANER-REC-08/scripts/capture_interface.py`
enumerated the accepted baseline `a83bbd8` against the running application
and wrote `evidence/interface-inventory.json` with twenty screenshots in
`evidence/before/`.

| Measure | At `a83bbd8` |
|---|---|
| Frontend components | 14 `.tsx` files, 3,190 lines |
| Stylesheet | 113 lines |
| Translation keys | en 217 / bn 216 |
| Hard-coded English strings in components | 113 |
| Navigation | one flat list, no grouping |
| Theme | one dark theme, no preference, no light mode |
| Workspaces in the initial JS chunk | all of them |

Two of the twenty-four inventory checks failed at the baseline and are
recorded as found: the collapsed sidebar rendered fifteen controls at
`font-size: 0`, and one declared view (`mobile`) could not be reached from
the navigation at all.

---

## 2. Tokens

Everything visual resolves to a custom property in `src/styles.css`. There
are no literal colours in components.

### 2.1 Geometry and rhythm

```
--radius-sm 4px   --radius 8px   --radius-lg 12px   --radius-pill 999px
--text-xs 11  --text-sm 12  --text-base 13  --text-md 15
--text-lg 18  --text-xl 22   --text-2xl 28        --leading 1.55
--border-width 1px   --focus-width 2px
--control-height 32px   --control-height-lg 38px   --target-min 32px
--transition 120ms ease
--z-sticky 10  --z-drawer 40  --z-dialog 50  --z-toast 60
```

The base text size is 13px and the control height 32px. That is deliberate
and is the difference between a consumer web page and a desk tool: this is
an information-dense interface for somebody who looks at it all day, and
the density is the point. `--target-min` keeps every interactive element at
or above 32px in its smallest dimension.

### 2.2 Typefaces

```
--font       "Noto Sans Bengali", "Segoe UI", system-ui, …
--font-mono  "Cascadia Mono", "Consolas", ui-monospace, monospace
```

Noto Sans Bengali leads the stack in **both** languages, not only in
Bangla. Bengali conjuncts render incorrectly when a font without them is
asked first and the browser falls back per glyph; putting the Bengali face
first and letting Latin fall through to Segoe UI keeps conjuncts intact
without switching stacks at runtime. Monospace is reserved for identifiers,
hashes and recovery codes — values that must be compared character by
character.

### 2.3 Colour

Two themes, defined as one set of semantic names. A component never knows
which theme is active.

| Role | Names |
|---|---|
| Ground | `--bg`, `--bg-raised`, `--surface`, `--surface-hover`, `--surface-sunk`, `--canvas` |
| Line | `--border`, `--border-strong` |
| Text | `--text`, `--text-muted`, `--text-faint`, `--text-on-accent` |
| Accent | `--accent`, `--accent-hover`, `--accent-sunk`, `--accent-soft` |
| Status | `--ok`, `--warn`, `--danger`, `--info`, `--neutral`, each with a `-soft` companion |
| Depth | `--shadow-drawer`, `--shadow-dialog`, `--scrim` |

The accent is a single restrained blue — `#3c9ae8` dark, its light
counterpart in `[data-theme="light"]` — used for links, focus rings,
primary actions and the current navigation item, and for nothing else. It
is SCANER's own identity, not a copy of a proprietary application's
palette. The status colours are the only other saturated colours in the
system, and each always means the same thing: green is a state the operator
can rely on, amber a state that needs attention, red a refusal.

`--text-faint` carries real information in this interface — the "enforced
server-side" lines, the provenance captions — so it is held to body-text
contrast, not to decoration contrast. Both theme values were re-picked from
measurement after the Phase O journey found them at 3.52:1 (light) and
4.02:1 (dark); see F-UX-006.

### 2.4 Theme selection

`Light`, `Dark` and `System`. The choice is stored under `scaner.theme` and
applied to `document.documentElement` as `data-theme`, so the very first
paint is already correct; `System` subscribes to
`prefers-color-scheme` and follows it live. The attribute is on the root
element rather than on a div inside the shell, because the sign-in and lock
screens exist outside the shell and were otherwise left in the wrong theme.

---

## 3. Components

The stylesheet defines the following, and components compose them rather
than styling themselves.

**Layout** `.shell` (grid: sidebar + main), `.stack`, `.row`, `.spread`,
`.split`, `.studio` (three-pane), `.page-head`, `.controls`, `.panel`,
`.card`, `.center`, `.table-wrap`.

**Controls** `button`, `button.primary`, `.btn-sm`, `.btn-group`,
`.icon-btn`, `.link-button`, `input`, `select`, `textarea`, `label`,
`progress`. Every control takes a visible focus ring of
`--focus-width` in `--accent` through `:focus-visible`. `:focus { outline:
none }` appears exactly once, immediately above the `:focus-visible` rule
that replaces it, so the ring follows keyboard focus and not a mouse
click — it is never removed without a replacement.

**Status and meaning** `.badge` with `warn`/`ok`/`neutral` variants,
`.status-*` per job state, `.error`, `.ok`, `.warning`, `.muted`,
`.tagline`, `.empty`.

**Workspace-specific, introduced in this batch** `.evidence-pane` and
`.review-tabs` (the OCR split screen), `.word-box` (the evidence
highlight), `.field-head` (a field's provenance and confidence badges),
`.page-scroll`, `.page-surface`, `.thumb-strip`, `.redact-box` (the PDF
workspace), `.vault-grid`, `.version-list`, `.instance-list` (the vault and
profile workspaces), `.stat` (dashboard figures).

**Empty states** `.empty` is a styled element, not a blank area. Every list
in the application renders one when it has nothing, and each says what
would put something there. A workspace that cannot reach the server says
so in `.error` with `role="alert"`; it never shows an empty list as though
it were current, which the Phase O negative test asserts.

---

## 4. The shell

```
┌──────────────┬──────────────────────────────────────────────┐
│ SCANER       │  Welcome, <name> · <workspace> · Role: <role> │
│ <tagline>    │            [☰] [Theme] [ভাষা] [Lock] [Logout] │
│              ├──────────────────────────────────────────────┤
│ WORKSPACE    │  encryption banner (ok or warning)            │
│  Dashboard   ├──────────────────────────────────────────────┤
│ QUICK TOOLS  │                                              │
│  Scan …      │   the workspace                              │
│ DOCUMENT …   │                                              │
│ AUTOMATION   │                                              │
│ DEVICES …    │                                              │
│ ADMINISTRA…  │                                              │
└──────────────┴──────────────────────────────────────────────┘
```

Navigation groups, exactly as section 7 asks:

| Group | Items |
|---|---|
| Workspace | Dashboard |
| Quick tools | Scan / Add document · Extract / Copy text · PDF & image tools |
| Document management | Documents · Profiles · Cases |
| Automation | Fill form · Templates · Batch & workflows |
| Devices and integrations | Devices |
| Administration | Sharing & collection · Jobs · **Sign-in security** · Audit\* · Settings\* |

\* Administrator only. The filter is `me.role === "admin"`, and the server
refuses the same operations independently — the interface not offering a
control is never what enforces it.

**Sign-in security is deliberately not administrator-only.** The second
factor belongs to the person signed in, not to the workspace, so every role
reaches it. Turning a factor off is the audited administrator reset, which
is the permission the server itself requires, so that control alone is
role-gated.

Every navigation button carries `data-view`, and the app-bar controls carry
`data-act`. The verification journeys address controls by those attributes
rather than by their labels, which is what lets the same journey run in
English and in Bangla.

`.skip-link` is the first focusable element and jumps to `#content`. The
sidebar collapses to icons; the collapsed state keeps each label as a
`title` and keeps every control at `--target-min`, which is the defect the
baseline inventory found.

---

## 5. Code splitting

`ScanStudio`, `OcrStudio`, `PdfTools` and `SecurityWorkspace` are
`React.lazy`; everything else is small enough that splitting it would cost
more in requests than it saves.

| Build | Initial JS | Gzip |
|---|---|---|
| Accepted baseline `a83bbd8` | 240.10 kB | 73.53 kB |
| REC-08 final | 254.42 kB | 79.65 kB |

The initial chunk is *larger* in absolute terms, and that is the honest
number: this batch added a design system, a dashboard, a settings
workspace, a security workspace, two hundred and sixty new translation
strings and several workspaces that did not exist. What changed is what is
no longer in it — `ScanStudio` 20.21 kB, `OcrStudio` 15.77 kB, `PdfTools`
8.54 kB and `SecurityWorkspace` 3.42 kB now load when they are opened, and
the pdf.js chunk (321.13 kB) and its worker (1,339.63 kB) are fetched only
when a PDF is opened.

Verifying that PDF operations still worked after the split is what found
**F-PDF-001**: the viewer had never rendered in a production build, because
the backend served `.mjs` as `text/plain` from this machine's registry and
Chromium refuses to execute such a module. The development server had
always masked it.

---

## 6. Accessibility, as built

| Requirement (section 6) | How it is met | Where it is checked |
|---|---|---|
| Keyboard navigation | No `tabindex` anywhere in the components; skip link first; drag-to-reorder in the PDF workspace has ↑/↓ keyboard equivalents | `10-…-Localization-and-Accessibility-Audit.md` |
| Visible focus | `--focus-width` ring in `--accent` on every interactive element; `outline: none` appears nowhere | stylesheet review |
| Accessible labels | Every control has a label, `aria-label` or text content | journey step "every control has an accessible name", 16 workspaces, 0 nameless |
| Meaningful status announcements | `role="alert"` on errors, `role="status"` on confirmations and state lines | journey negative tests |
| Contrast | Measured, not judged | F-UX-006; worst sample 5.02:1 light, 5.69:1 dark |
| Minimum target size | `--target-min: 32px`, including collapsed navigation | baseline inventory defect, now passing |
| Keyboard alternative to drag-and-drop | PDF page reordering and file import both have one | Phase H |

---

## 7. What the design system does not do

Stated so that nobody reads more into it than it claims.

* It is not a component library with its own package or documentation site.
  It is one stylesheet and a set of conventions.
* It has no animation system beyond `--transition`. `prefers-reduced-motion`
  is honoured by reducing every animation and transition to ~0ms.
* It has no print stylesheet.
* `--z-drawer`, `--z-dialog` and `--z-toast` are reserved, and there is no
  general dialog or toast component yet; confirmations are inline.
* Display scaling above 100% has not been photographed on this machine; see
  deliverable 05 for what was and was not captured.
