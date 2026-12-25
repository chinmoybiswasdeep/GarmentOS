# Design checks

Checked on 24 December 2026 against section 7 of the [integration specification](../INTEGRATION_SPEC.md),
on the browser-test databases (small synthetic dataset), in Chromium through Playwright. Light mode only: there
is no dark mode.

## Tokens

The theme is in `apps/textileflow/frontend/src/styles.css`. Values follow the section 7 table, with one
addition: `control` (#7B8C8A) for input and button borders, because the divider colour (#D5DDD8) is 1.4:1
against a panel, below the 3:1 that WCAG 1.4.11 asks of a control's edge. The sidebar's focus ring uses the
selection colour, since the focus colour is too dark to see there. Chart series run in a fixed order: teal,
blue, ochre, plum, green. Slate was left out: the palette validator measured its chroma at 0.025, which reads as
grey next to the others. The five series pass the validator's lightness, chroma, colour-vision separation
(worst adjacent pair ΔE 15.5, deutan) and contrast checks on white and on the canvas.

Typeface: `Inter, system-ui, ...`; no font is downloaded, so machines without Inter show the system face.
Numbers use tabular figures throughout.

## Contrast

`.venv/bin/python scripts/validation/contrast.py` (exit 0). Text pairs need 4.5:1, control edges, focus rings
and chart marks 3:1. Translucent sidebar text is blended with the sidebar before it is measured.

| Foreground | Background | Ratio | Minimum | Use |
|---|---|---|---|---|
| ink | canvas | 13.46 | 4.5 | body text on the page background |
| ink | surface | 14.82 | 4.5 | text in panels and tables |
| ink | surface-muted | 12.66 | 4.5 | text in table headers and hovered rows |
| muted | surface | 6.09 | 4.5 | secondary text in panels |
| muted | canvas | 5.53 | 4.5 | page notes |
| muted | surface-muted | 5.20 | 4.5 | table header labels, plain tags |
| primary | surface | 7.78 | 4.5 | links in panels |
| primary | canvas | 7.07 | 4.5 | links on the page background |
| white | primary | 7.78 | 4.5 | primary button text |
| white | primary-hover | 10.40 | 4.5 | primary button text, hovered |
| sidebar-text | sidebar | 12.36 | 4.5 | selected navigation entry |
| sidebar-text/80 | sidebar | 8.44 | 4.5 | navigation entries |
| sidebar-text/60 | sidebar | 5.43 | 4.5 | navigation group names |
| good | good-wash | 5.50 | 4.5 | success tag |
| warn | warn-wash | 5.40 | 4.5 | warning tag and notices |
| bad | bad-wash | 5.27 | 4.5 | danger tag and error messages |
| info | info-wash | 5.82 | 4.5 | information tag |
| bad | surface | 6.35 | 4.5 | danger text in panels |
| good | surface | 6.41 | 4.5 | success text in panels |
| warn | canvas | 5.73 | 4.5 | mode notice in the top bar |
| control | surface | 3.52 | 3.0 | input and button borders |
| focus | surface | 4.73 | 3.0 | focus ring on panels |
| focus | canvas | 4.29 | 3.0 | focus ring on the page background |
| sidebar-mark | sidebar | 7.19 | 3.0 | focus ring in the navigation |
| sidebar-mark | sidebar | 7.19 | 3.0 | selected navigation marker |
| series-1 | surface | 4.32 | 3.0 | chart series 1 |
| series-2 | surface | 5.31 | 3.0 | chart series 2 |
| series-3 | surface | 3.42 | 3.0 | chart series 3 |
| series-4 | surface | 5.38 | 3.0 | chart series 4 |
| series-5 | surface | 4.15 | 3.0 | chart series 5 |

## Automated accessibility checks

`e2e/screens.spec.ts`, axe-core 4.14.1 with the WCAG 2.0, 2.1 and 2.2 A and AA rules, on 26 pages at 1440 px
as the factory owner, plus the document review page as a merchandiser. The test fails on any serious or
critical violation. Result of the last run: no violation of any impact ([axe-results.json](axe-results.json)).
The first run found one serious problem, on the floor map: the station buttons were named "Cutting: 2
batches" while showing "CUT" and "2 batches", so a person using speech input could not say what they see. The
names now begin with the visible text ("CUT 2 batches, Cutting").

Automated rules find some problems; they do not show that a page conforms. Not done: a pass with a screen
reader, a check of every dialog's focus order beyond the existing tests, and a check of the charts' text
alternatives beyond their "Show table" buttons.

## Widths, zoom and states

The same spec opens the overview, orders, an order, fabric inspection, the floor, alerts and health at 375,
768, 1024, 1440 and 1920 px. At 320 px, the width of a 1280 px window at 200 % zoom, none of these pages
scrolls sideways; wide tables scroll inside their own panel. It also checks keyboard focus from the skip link,
an empty list, a permission refusal (no "Try again", no export button, a hint to ask an administrator) and
the phone menu.

Screenshots are in [docs/images/screens](../images/screens) (`E2E_SHOTS=<folder> scripts/dev.py e2e
screens.spec.ts` makes them again). Fixed after looking at them: the sidebar colour stopped at the first
screen in long pages; the sidebar needed scrolling at 900 px height; distance labels on the floor map sat on
the aisle lines; order numbers wrapped on a phone; the permission refusal offered "Try again"; an alert's tags
spread down its row; the delivery chart's "Late" series is now ochre rather than a second cool colour.

Not checked: the loading state (it lasts a few milliseconds on this machine), real browser zoom (the 320 px
width stands in for it), Firefox and Safari, and very long values beyond what the demo data holds.
