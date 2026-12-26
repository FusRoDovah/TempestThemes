# TempestThemes

The shared theme system for every Tempest application: TempestHome, TempestPlayer,
TempestDL, TempestRead, TempestEdit, TempestTrack and anything that comes later.

**Create a theme once, use it in every Tempest app.** Every app bundles this package,
so themes work offline and **no app needs TempestHome** to load or change its theme.
TempestHome adds the Theme Creator and lets you theme every app from one place, but it is optional.

## What is in here

| Folder | Contents |
|---|---|
| `themes/<id>/` | Built-in themes: `theme.json` (colors, shape, fonts) + `motif.svg` (animated background art), and in custom themes optionally `backdrop.png/.jpg/.webp` (background picture) |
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
- **Backdrop** (optional): a background picture under the motif, with its opacity, blur (0–40 px),
  darkening (`dim`), `fit` (`cover` or `contain`) and `position` (`center`, `top`, `bottom left`, …).
  Apps that do not support it ignore it and still show the rest of the theme.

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
- The background picture is a separate file, never part of the motif. It must be a PNG, JPEG or
  WebP file of the type its name says, at most 6 MB, 10000 px a side and 40 megapixels (read from its
  header, so a small file cannot unpack into a huge picture). The web adapter only sets it as an
  `<img>` source, never in CSS, and accepts only PNG/JPEG/WebP `data:` URLs, `blob:`, `http(s):` and
  relative addresses.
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
store.save_theme(old, svg, store.version_backdrop("my-theme", version))   # restoring is saving an old version again
```

A theme with a background picture is saved with the picture as bytes or a file path. Its file name
is set from its type. Saving again without a picture keeps the one the theme has, so changing only
its opacity does not resend it. History keeps each picture once, however many versions use it.
A `.tempest-theme` file carries the picture as base64 in `backdropImage`.

Apps with a version before 0.3.0 ignore the picture. If one of them saves changes to such a theme,
the picture is lost, and newer versions then show the theme without it.

```python
data["backdrop"] = {"file": "backdrop.png", "opacity": 0.6, "blur": 8, "dim": 0.35}
store.save_theme(data, motif_svg, r"C:\Pictures\iroha.webp")   # saved as backdrop.webp
resolved.backdrop_data_url()                                    # "data:image/webp;base64,..." or None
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
<script>TempestTheme.apply(themeJson, { motifSvg: motifText, motifHost: document.getElementById("motif"),
                                     backdropSrc: backdropDataUrl });</script>
```

`backdropSrc` is the theme's picture (from `resolved.backdrop_data_url()`, or an address the app
serves it at). It is drawn in the motif host, under the motif.

Apps can also show pictures of their own and take colors from them, for example a title's banner
in TempestTrack:

```js
TempestTheme.showBackdrop(host, bannerUrl, { opacity: 0.5, blur: 12, dim: 0.4, position: "top" });
var colors = TempestTheme.colorsFromImage(loadedImg, 5);   // main colors, most striking first
TempestTheme.apply(TempestTheme.tint(theme, colors[0]), { ... });   // accents from the picture
```

`tint` (and `tint_colors` in Python, which gives the same result) changes only primary, secondary,
accent and their text colors, and keeps 3:1 contrast for accents on cards and 4.5:1 for button text.
`colorsFromImage` returns `[]` for a picture from another site the page may not read (no CORS).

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
- [x] Background pictures in themes, and colors from a picture (0.3.0). No app lists the `backdrop` capability in `schema/apps.json` yet; add it there when an app shows them
- [ ] Light-mode themes (the schema supports them; none are built in yet)

## License

TempestThemes is free software under the [GNU General Public License, version 3](LICENSE): the code, schemas, theme files and background art.

## Font licenses

All bundled fonts are under the SIL Open Font License 1.1, except Ubuntu (Ubuntu Font Licence 1.0).
Each font's license is in its folder under `fonts/`.
