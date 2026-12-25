# TempestThemes

The shared theme system for every Tempest application: TempestHome, TempestPlayer,
TempestDL, TempestRead, TempestEdit, TempestTrack and anything that comes later.

**Create a theme once, use it in every Tempest app.** Every app bundles this package,
so themes work offline and **no app needs TempestHome** to load or change its theme.
TempestHome adds the Theme Creator and lets you theme every app from one place, but it is optional.

## What is in here

| Folder | Contents |
|---|---|
| `themes/<id>/` | Built-in themes: `theme.json` (colors, shape, fonts) + `motif.svg` (animated background art) |
| `schema/` | `tempest-theme.v1.schema.json` (theme format) and `motif-allowlist.json` (what background art may contain) |
| `fonts/` | Every font a theme may use, bundled locally (no Google Fonts requests). `fonts.json` lists them |
| `motifs/animations.css` | The fixed library of background animations (`tm-spin`, `tm-slime`, …) |
| `web/` | Adapter for apps with an HTML interface (pywebview): `tempest-theme.js`, `tempest-theme.css`, `fonts.css` |
| `python/tempest_themes/` | Python package: loading and validating themes, contrast checks |
| `gallery/` | Offline preview of every built-in theme: open `gallery/index.html` |
| `reference/` | The original Stitch theme mockups the built-in themes were converted from |
| `tools/` | Converter, font download, build scripts |
| `tests/` | Python tests and browser tests for the web adapter |

## Theme format (schema version 1)

A theme controls:

- **Colors**: 19 color tokens, `#RRGGBB` or `#RRGGBBAA`.
- **Shape**: `roundness` (base corner radius, 0–20 px) and `borderWidth` (1 or 2 px).
- **Typography**: a `heading` and a `body` font, each an id from `fonts/fonts.json`.
- **Motif** (optional): animated SVG background art and its opacity.

Not part of a theme, on purpose: the monospace font, font sizes, spacing and density.
Those stay fixed or belong in each app's own settings, so a theme can never break a layout.

### Safety

Themes are data and are never executed.

- Colors must match `#RRGGBB` / `#RRGGBBAA`.
- Fonts must be bundled ids, so a theme cannot point at a font file or a URL.
- `motif.svg` may only use the elements, attributes and animation classes in
  `schema/motif-allowlist.json`. No scripts, styles, event handlers, images,
  `<use>`, `<foreignObject>` or external references. The web adapter rebuilds the SVG from that
  allowlist and gives its ids a unique prefix.
- Invalid values fall back to the Default theme's values in the web adapter. The validator
  rejects the whole theme on import.

## Shared theme folder

```python
from tempest_themes import ThemeStore, ConfigWatcher

store = ThemeStore("tempestdl")      # your app's id
store.ensure()                        # creates %APPDATA%\Tempest if no Tempest app has yet
resolved = store.resolve()            # theme to show now: resolved.theme.data, resolved.motif_svg
store.set_app_theme("retrowave")      # this app's own theme picker
store.set_app_theme(None)             # follow the global theme again
ConfigWatcher(store, on_change=lambda r: apply_to_window(r)).start()
```

Precedence: an app's own override, then the global theme, then the app default (`default`).
`resolve()` never fails: if the shared folder is missing or broken it uses the app's
last good theme, then the bundled copy. Imported themes are checked like built-in ones and
never replace an existing theme (they get `-2`, `-3`, … ids). Built-in themes cannot be deleted.

Theme editors save custom themes with `save_theme`. It validates everything first and swaps the
theme in whole, so other apps never read half a theme. Built-in themes are never changed.

```python
data["id"] = store.new_theme_id("My theme")     # a free id for a new theme
store.save_theme(data, motif_svg)                # new theme, or a new version of a custom one
store.theme_history("my-theme")                  # earlier saved versions (the newest 20)
old, svg = store.read_version("my-theme", version)
store.save_theme(old, svg)                       # restoring is saving an old version again
```

## Using it in an app

### Python apps (pywebview)

```
# requirements.txt — pin a release tag
tempest-themes @ git+https://github.com/FusRoDovah/TempestThemes@v0.1.0
```

```python
from tempest_themes import data_dir, load_theme
theme = load_theme(data_dir() / "themes" / "default")
web = data_dir() / "web"       # serve these files to the window
```

In the page:

```html
<link rel="stylesheet" href="web/fonts.css">
<link rel="stylesheet" href="web/tempest-theme.css">
<link rel="stylesheet" href="motifs/animations.css">
<script src="web/tempest-theme.data.js"></script>
<script src="web/tempest-theme.js"></script>
<div class="t-motif" id="motif"></div>
<script>TempestTheme.apply(themeJson, { motifSvg: motifText, motifHost: document.getElementById("motif") });</script>
```

The adapter sets CSS variables such as `--t-primary`, `--t-surface`, `--t-on-surface`,
`--t-radius`, `--t-border-width`, `--t-font-heading` and `--t-font-body`. Each color also has an
`-rgb` variant, for example `--t-primary-rgb: 0 229 255`, for use as `rgb(var(--t-primary-rgb) / 0.2)`.

### TempestPlayer (C++ / Qt)

Player reads the same theme folder with its own small Qt loader (`Infrastructure/Themes` in the
Player repo) and pins a release tag of this repo through CMake `FetchContent`; the themes and fonts
of that tag are built into the program as Qt resources. It uses colors, fonts, roundness and border width.

## Development

```
python tools/fetch_fonts.py          # download bundled fonts (already committed)
python tools/convert_reference.py    # reference/ -> themes/ (one-time conversion)
python tools/build_web.py            # fonts.json + allowlist -> web/ data files
python tools/build_gallery.py        # themes -> gallery/themes.js
python -m unittest discover -s tests -v
```

Open `tests/web/adapter-test.html` in a browser to run the web adapter tests.

To release, raise the version in `pyproject.toml` and `python/tempest_themes/__init__.py` and push a tag like `v1.2.0`. GitHub then runs the tests and publishes the release, see `.github/workflows/release.yml`.

## Status

- [x] Schema v1, 12 built-in themes, bundled fonts, web adapter, validation, gallery, tests
- [x] Shared theme folder (`%APPDATA%\Tempest\`) and `theme-config.json`: global, individual and global-with-overrides modes, last-good fallback, import/export, live change watcher, compatibility report
- [x] TempestPlayer support (Qt loader in the Player repo)
- [ ] Light-mode themes (the schema supports them; none are built in yet)

## License

TempestThemes is free software under the [GNU General Public License, version 3](LICENSE): the code, schemas, theme files and background art.

## Font licenses

All bundled fonts are under the SIL Open Font License 1.1, except Ubuntu (Ubuntu Font Licence 1.0).
Each font's license is in its folder under `fonts/`.
