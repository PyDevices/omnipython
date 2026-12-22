## v0.0.27rc2 (2026-12-22)

- pdwidgets uses the top-level `inputevents` and `keycodes` modules. PyPI installs require OmniPython 0.10.0rc33 or later.

## v0.0.27rc1 (2026-12-14)

- Needs omnipython 0.9.1rc4 or later: `events` and `keys` now come from the `omnipython` package
- The display sends each changed area in bands instead of row by row, so a redraw takes far fewer transfers
- Hidden widgets cost nothing per tick, and what waits under them draws when they show again
- A button under an open dialog no longer draws over it
- Text too long for a `Label` or `TextBox` is clipped to the widget
- A raised `Card` repaints only the part under a changed child, so its other children stay drawn
- Long lists of widgets, each placed below the one before, no longer overflow a board's stack
- `Gauge` takes a `text_color`, and a toast stays centered when its text changes
- The shipped icons are one file per size, which takes less space on a board; `pdwidgets.icons.<name>_<size>dp` names work as before in an `Icon`, but aren't modules to import any more: `pdwidgets.icons.load()` reads one directly

## v0.0.26 (2026-11-17)

- Final release on PyPI, on omnipython 0.8.0, palettes 0.1.0 and pygraphics 0.2.0

## v0.0.26.dev0 (2026-11-15)

- Console: `readinto` reads from the reader you gave it (#622)
- Type stubs ship in the wheel, for the package, its 49 widgets and 79 icons (#621)
- Install docs point at lib.omnipython.org (#603)

## v0.0.25 (2026-10-22)

- The release candidate, promoted to a final: pdwidgets now lives in the pydevices repository, in its `pdwidgets/` folder, and releases from there with tags named `pdwidgets-vX.Y.Z`. The package, its import name and its version numbers are unchanged.

## v0.0.25rc1 (2026-10-20)

- pdwidgets now lives in the pydevices repository, in its `pdwidgets/` folder, and releases from there with tags named `pdwidgets-vX.Y.Z`. The package, its import name and its version numbers are unchanged. Its docs, issues and source links point at pydevices.

## v0.0.24 (2026-09-24)

- Smoke test: skip scripts that need a sibling gallery checkout
- Docs: current releases are on TestPyPI; PyPI holds an older release parked to reserve the name (#28)
- docs: add pdwidgets newcomer guide (#27)
- README: a CircuitPython freeze can carry pdwidgets; no aggregator named
- requires-python is >=3.11: the org dropped 3.10 and this repo was missed
- Cold-eyes #25: tier every platform claim, stop denying PyPI, and make the docs checkable
- Sort pathlib within the stdlib block
- scripts: derive the package root from pyproject.toml, not src/
- manifest: describe the aggregator generically in the docstring
- docs theme: the header bar takes a deeper cyan
- docs theme: the Instrument palette
- docs theme: extra.css is now synced from dotgithub
- docs theme: drop the dead .color-swatch rule
- docs(theme): consolidate every color into the token blocks

## v0.0.23 (2026-08-29)

- Adopt publishing-v6 (MIP second-publication race fix)
- Fix documentation defects found by API audit

## v0.0.23.dev1 (2026-08-29)

- Grant publishing-v5's permission ceiling (assets + OIDC)
- Adopt publishing-v5 and release-PR automation (Phase 1 batch 1)
- ci: bump the actions group across 1 directory with 2 updates (#21)
- Use direct WebAssembly host for documentation demos

