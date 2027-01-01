# SCANER — Localization and Accessibility Audit

**Deliverable 10 · SCANER-REC-08 · branch `recovery/REC-08`**

Sections 18 and 6 of the brief. What is enforced, how it is enforced, what
was measured, and what is still not covered.

---

## Part One — Localization (section 18, F-UX-002)

### 1.1 The state at the accepted baseline

| Measure | `a83bbd8` | REC-08 |
|---|---|---|
| English keys | 217 | **543** |
| Bangla keys | 216 | **543** |
| Missing in Bangla | 1 | **0** |
| Hard-coded English strings in components | 113 | **0** (4 reviewed exemptions) |
| Parity enforcement | none | **the type system** |

### 1.2 How the missing-key check works

Section 18 asks for "a missing-translation-key check". It is in two halves,
and the first half is not a script.

**The compiler.** `i18n.ts` declares:

```ts
export type Strings = Record<keyof typeof en, string>;
const bn: Strings = { … };
```

A Bangla key that is missing is a **type error**, caught by
`npm run typecheck` and by the production build. It cannot appear at
runtime as a silently English label, and it cannot be forgotten, because a
script somebody has to remember to run is a script that eventually is not
run. A type is not forgettable.

**The script.** `audit/SCANER-REC-08/scripts/check_localization.py` finds
what a type cannot see: a string typed straight into a component, which has
no key and therefore cannot be missing one. It scans JSX text, quoted
phrases, `aria-label` / `title` / `placeholder` / `alt` attributes and
status setters.

It is deliberately noisy rather than clever. It reports **candidates**, and
the report names the ones that are genuinely not translatable — because a
checker that silently decides something is fine is the thing this batch
exists to stop.

```
$ python audit/SCANER-REC-08/scripts/check_localization.py
key parity: en=543 bn=543 missing_in_bn=none type_enforced=True
untranslated string candidates: 0
reviewed, not translatable: 4
    ActivityWorkspaces.tsx:159  document.create
        an example audit action key; section 18 forbids translating keys
    App.tsx:126                 Professional Workspace
        a pre-filled value the operator types over, not a label
    Documents.tsx:200           SHA-256
        the name of an algorithm
    SettingsWorkspace.tsx:125   English
        a language's own name, in a language chooser
```

Ninety candidates at the start of the batch; zero now.

### 1.3 What is deliberately never translated

Section 18: *"Do not translate internal field keys, IDs, document numbers
or user-entered source values."*

| Never translated | Why |
|---|---|
| Field registry keys (`document_number`, `issue_date`, …) | They are identifiers shared with the extension and the companion |
| Audit action names (`document.create`) | The same string must be greppable in logs in either language |
| Document numbers, hashes, job and profile IDs | Data, not language |
| Operator-entered values | The operator's own words |
| Language names in the chooser | A chooser that renames the language you are looking for is useless |

The two language names in the chooser read **English** and **বাংলা** — each
in its own script, in both interface languages.

### 1.4 Bengali rendering

`--font` puts `"Noto Sans Bengali"` **first** in both languages, ahead of
Segoe UI. This is not cosmetic: Bengali conjuncts break when a font without
them is asked first and the browser falls back glyph by glyph. Leading with
the Bengali face and letting Latin fall through keeps conjuncts intact
without switching font stacks at runtime.

### 1.5 Persistence and mixed language

The language choice is stored under `scaner.lang` and survives a reload.
The workspace's own stored `language` setting is applied on load, and an
explicit choice made in this browser wins over it — a preference the server
keeps and the interface ignores is not a preference, which is what it was
at the baseline.

Mixed-language labels are prevented structurally: every label comes from
one dictionary object chosen once per render, so a screen cannot be half
translated. What a reader will still see in Bangla are the four exemptions
above, plus data.

### 1.6 Runtime evidence

The journey does not trust the switch. It samples the **rendered text** and
counts Bengali characters on screen in four combinations:

| Capture | File |
|---|---|
| Light / English | `evidence/after/shell-light-en.png` |
| Dark / English | `evidence/after/shell-dark-en.png` |
| Light / Bangla | `evidence/after/shell-light-bn.png` |
| Dark / Bangla | `evidence/after/shell-dark-bn.png` |

"Bangla" in this report therefore means Bengali characters were counted in
the rendered page, not that a toggle was clicked.

### 1.7 Not covered

* **No native-speaker review.** The Bangla strings are written to be
  correct and plain, and no Bengali-speaking reviewer has read them. That
  is a real limitation and belongs to the owner, not to a test.
* **No right-to-left support.** Neither language needs it; nothing claims
  it.
* **No date, number or currency localization.** Dates render through
  `toLocaleString()` with the browser's locale, which is not the same thing
  as the interface language. Nothing in the product currently formats
  currency.
* **Server messages are English.** An error the server generates — the
  title in a problem+json payload — reaches the screen in English in both
  languages. The interface's own refusals are translated; the server's are
  not. This is a known, bounded gap.

---

## Part Two — Accessibility (section 6)

### 2.1 Requirement by requirement

| Requirement | Implementation | Evidence |
|---|---|---|
| Keyboard navigation | No `tabindex` anywhere; document order is the tab order; `.skip-link` is the first focusable element and jumps to `#content` | Journey: every workspace enumerated |
| Visible focus | `:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px }`. `outline: none` appears exactly once, immediately above the rule that replaces it | Stylesheet |
| Accessible labels | Every control has a label, `aria-label`, or text content | Journey, 16 workspaces: **0 nameless controls** |
| Screen-reader-compatible controls | Native elements throughout — `button`, `input`, `select`, `table`, `progress`, `dl`. No custom widget re-implements a native control | Component review |
| Meaningful status announcements | `role="alert"` on every error, `role="status"` on confirmations and state lines | Journey negative tests read these nodes |
| Adequate contrast | Measured, not judged | §2.2 |
| Minimum touch targets | `--target-min: 32px`, including the collapsed sidebar | Baseline inventory defect, now passing |
| Keyboard alternative to drag-and-drop | PDF page reordering has ↑/↓; file import has a file picker beside the drop zone | Phase H |

### 2.2 Contrast, measured

The Phase O journey samples computed colours from the running page and
computes the ratio. It found two failures — **F-UX-006**:

| Element | Before | Requirement |
|---|---|---|
| `.tagline`, light | 3.52 : 1 | 4.5 : 1 |
| `.tagline`, dark | 4.02 : 1 | 4.5 : 1 |
| `button.primary`, dark | 3.01 : 1 | 4.5 : 1 |

`.tagline` carries real information in this interface — the "enforced
server-side" lines, provenance captions, help text — so it is held to
body-text contrast rather than to decoration contrast.

`--text-faint` was re-picked in both themes **from the measurement**. For
the primary button, the dark theme's accent has to stay bright enough to
read as a link against the background, so the button takes **dark text on
the bright accent** (6.34 : 1) instead of light text on a darkened one;
that keeps the accent meaning one thing across links, focus rings and
buttons.

After: worst sample **5.02 : 1** light, **5.69 : 1** dark.

### 2.3 Reduced motion

```css
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after {
    animation-duration: .001ms !important;
    transition-duration: .001ms !important;
  }
}
```

### 2.4 A defect worth naming

**F-UX-007.** `.stat` had `flex-direction` and `align-items` and no
`display: flex`, so neither applied and a dashboard card rendered
`---DocumentsCould not be read` as a single line. A rule that cannot apply
is worse than no rule, because it looks as though the layout was decided.

### 2.5 Not covered

* **No screen reader was run.** NVDA and Narrator were not used. The
  controls are native elements with names, which is the necessary
  condition, not the sufficient one. A screen-reader pass is an owner
  action.
* **No automated accessibility audit tool** (axe, Lighthouse) was run;
  installing one is a dependency change that is not authorised.
* **No keyboard-only walkthrough by a person.** Tab order is structural and
  was not driven end to end by hand.
* **No high-contrast-mode check.** Windows high contrast forces its own
  colours and was not tested.
* **Display scaling above 100% is emulated**, not real; see deliverable 05.

These five are in deliverable 09's owner checklist.
