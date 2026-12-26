/* Tempest theme web adapter (schema version 1).
 *
 * Load order in an app's page:
 *   <link rel="stylesheet" href=".../web/fonts.css">
 *   <link rel="stylesheet" href=".../web/tempest-theme.css">
 *   <link rel="stylesheet" href=".../motifs/animations.css">
 *   <script src=".../web/tempest-theme.data.js"></script>
 *   <script src=".../web/tempest-theme.js"></script>
 *
 * Then:  TempestTheme.apply(themeJson, { motifSvg: "<svg ...>", motifHost: element,
 *                                     backdropSrc: "data:image/webp;base64,..." })
 *
 * Themes are data. Nothing in a theme is executed: colors are checked against a strict
 * pattern, fonts must be bundled ids, and the motif SVG is rebuilt from an allowlist.
 * Any invalid value falls back to the Default theme's value instead of breaking the page.
 *
 * Background pictures: a theme's own picture (theme.backdrop, its file given by the app as
 * backdropSrc) is drawn under the motif. Apps can also show any picture they choose, such as a
 * title's banner, with showBackdrop(), take its colors with colorsFromImage() and tint a theme
 * with them with tint(). A picture is only ever set as an <img> source, never put into CSS.
 */
(function (global) {
  "use strict";

  var DATA = global.TempestThemeData;
  if (!DATA) throw new Error("tempest-theme.data.js must be loaded before tempest-theme.js");

  var SVG_NS = "http://www.w3.org/2000/svg";
  var HEX = /^#([0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})$/;
  var LOCAL_URL = /^url\(#([A-Za-z][A-Za-z0-9_-]*)\)$/;
  var COLOR_KEYS = ["primary", "onPrimary", "secondary", "onSecondary", "accent", "danger", "onDanger",
    "success", "warning", "background", "surfaceLowest", "surfaceLow", "surface", "surfaceHigh",
    "surfaceHighest", "onSurface", "onSurfaceVariant", "outline", "border"];

  // Default theme values: the fallback for anything missing or invalid.
  var FALLBACK = {
    colors: {
      primary: "#00E5FF", onPrimary: "#00363D", secondary: "#98D0DA", onSecondary: "#00363D",
      accent: "#C3F5FF", danger: "#FF5449", onDanger: "#0B0514", success: "#34D399", warning: "#FEC931",
      background: "#080F11", surfaceLowest: "#080F11", surfaceLow: "#151D1EEB", surface: "#192122E0",
      surfaceHigh: "#242B2D", surfaceHighest: "#2E3638", onSurface: "#DCE4E5", onSurfaceVariant: "#BAC9CC",
      outline: "#849396", border: "#3B494CD9"
    },
    shape: { roundness: 8, borderWidth: 1 },
    typography: { heading: "space-grotesk", body: "ubuntu" }
  };

  function kebab(key) { return key.replace(/[A-Z]/g, function (m) { return "-" + m.toLowerCase(); }); }

  function hexToCss(hex) {
    var h = hex.slice(1);
    var r = parseInt(h.slice(0, 2), 16), g = parseInt(h.slice(2, 4), 16), b = parseInt(h.slice(4, 6), 16);
    var a = h.length === 8 ? Math.round(parseInt(h.slice(6, 8), 16) / 255 * 1000) / 1000 : 1;
    return { css: a === 1 ? "rgb(" + r + " " + g + " " + b + ")" : "rgb(" + r + " " + g + " " + b + " / " + a + ")",
             channels: r + " " + g + " " + b };
  }

  function fontStack(id, role) {
    var f = DATA.fonts[id];
    if (!f || f.roles.indexOf(role) === -1) f = DATA.fonts[FALLBACK.typography[role]];
    var generic = role === "mono" ? "monospace" : "sans-serif";
    return { stack: '"' + f.family + '", ' + generic, weight: f.headingWeight };
  }

  function intIn(v, lo, hi, dflt) { return (typeof v === "number" && v % 1 === 0 && v >= lo && v <= hi) ? v : dflt; }
  function numIn(v, lo, hi, dflt) { return (typeof v === "number" && isFinite(v) && v >= lo && v <= hi) ? v : dflt; }

  // --- background pictures ---------------------------------------------------------

  var BACKDROP_DEFAULTS = { opacity: 0.6, blur: 0, dim: 0.35, fit: "cover", position: "center" };
  var POSITIONS = ["center", "top", "bottom", "left", "right", "top left", "top right", "bottom left", "bottom right"];
  var DATA_IMAGE = /^data:image\/(png|jpeg|webp);base64,[A-Za-z0-9+\/]+={0,2}$/;
  var SCHEME = /^([A-Za-z][A-Za-z0-9+.-]*):/;

  /** Picture settings with every value checked; anything missing or invalid takes its default. */
  function backdropSettings(b) {
    b = (b && typeof b === "object") ? b : {};
    return {
      opacity: numIn(b.opacity, 0, 1, BACKDROP_DEFAULTS.opacity),
      blur: intIn(b.blur, 0, 40, BACKDROP_DEFAULTS.blur),
      dim: numIn(b.dim, 0, 1, BACKDROP_DEFAULTS.dim),
      fit: b.fit === "contain" ? "contain" : "cover",
      position: POSITIONS.indexOf(b.position) !== -1 ? b.position : BACKDROP_DEFAULTS.position
    };
  }

  /** Whether a picture address may be shown: a PNG/JPEG/WebP data: URL, blob:, http(s): or a relative path. */
  function safeSrc(src) {
    if (typeof src !== "string" || !src || src.length > 12 * 1024 * 1024) return false;
    var scheme = SCHEME.exec(src);
    if (!scheme) return src.indexOf("\\") === -1;
    var name = scheme[1].toLowerCase();
    if (name === "data") return DATA_IMAGE.test(src);
    return name === "blob" || name === "http" || name === "https";
  }

  function clearBackdrop(host) {
    var old = host.querySelectorAll(":scope > .t-backdrop");
    for (var i = 0; i < old.length; i++) host.removeChild(old[i]);
  }

  /**
   * Draw a picture as the bottom layer of host (under a motif drawn there), or remove it (src null).
   * settings: { opacity 0-1, blur 0-40 px, dim 0-1 (darkening with the theme's background color),
   *             fit "cover"|"contain", position "center"|"top"|... }
   * Returns the layer element, or null if nothing is shown.
   */
  function showBackdrop(host, src, settings) {
    if (!host) return null;
    clearBackdrop(host);
    if (!src || !safeSrc(src)) return null;
    var s = backdropSettings(settings);
    var layer = document.createElement("div");
    layer.className = "t-backdrop";
    var img = document.createElement("img");
    img.className = "t-backdrop-img";
    img.alt = "";
    img.decoding = "async";
    img.draggable = false;
    img.style.objectFit = s.fit;
    img.style.objectPosition = s.position;
    img.style.opacity = String(s.opacity);
    if (s.blur) {
      img.style.filter = "blur(" + s.blur + "px)";
      img.style.transform = "scale(" + (1 + s.blur / 200) + ")"; // hides the soft edges blur leaves
    }
    img.addEventListener("error", function () { if (layer.parentNode) layer.parentNode.removeChild(layer); });
    img.src = src;
    var dim = document.createElement("div");
    dim.className = "t-backdrop-dim";
    dim.style.opacity = String(s.dim);
    layer.appendChild(img);
    layer.appendChild(dim);
    host.insertBefore(layer, host.firstChild);
    return layer;
  }

  // --- colors ----------------------------------------------------------------------
  // tint() mirrors tint_colors in python/tempest_themes/colors.py step for step. Change both together.

  function parseHex(hex) {
    var h = hex.slice(1);
    return { r: parseInt(h.slice(0, 2), 16), g: parseInt(h.slice(2, 4), 16), b: parseInt(h.slice(4, 6), 16),
             a: h.length === 8 ? parseInt(h.slice(6, 8), 16) / 255 : 1 };
  }
  function pyRound(v) { // Python's round(): halves go to the even neighbor
    var f = Math.floor(v), d = v - f;
    return d > 0.5 ? f + 1 : d < 0.5 ? f : (f % 2 === 0 ? f : f + 1);
  }
  function toHex(c) {
    return "#" + [c.r, c.g, c.b].map(function (v) { return (v < 16 ? "0" : "") + v.toString(16).toUpperCase(); }).join("");
  }
  function over(fg, bg) {
    return { r: pyRound(fg.r * fg.a + bg.r * (1 - fg.a)), g: pyRound(fg.g * fg.a + bg.g * (1 - fg.a)),
             b: pyRound(fg.b * fg.a + bg.b * (1 - fg.a)), a: 1 };
  }
  function lum(c) {
    function lin(v) { var s = v / 255; return s <= 0.04045 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4); }
    return 0.2126 * lin(c.r) + 0.7152 * lin(c.g) + 0.0722 * lin(c.b);
  }
  /** WCAG 2 contrast ratio of two #RRGGBB colors or {r,g,b,a} objects. */
  function contrast(fg, bg) {
    if (typeof fg === "string") fg = parseHex(fg);
    if (typeof bg === "string") bg = parseHex(bg);
    if (fg.a < 1) fg = over(fg, bg);
    var l1 = lum(fg), l2 = lum(bg);
    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
  }
  function toHsl(c) {
    var r = c.r / 255, g = c.g / 255, b = c.b / 255;
    var hi = Math.max(r, g, b), lo = Math.min(r, g, b), light = (hi + lo) / 2;
    if (hi === lo) return [0, 0, light];
    var d = hi - lo, sat = light > 0.5 ? d / (2 - hi - lo) : d / (hi + lo), hue;
    if (hi === r) hue = (g - b) / d + (g < b ? 6 : 0);
    else if (hi === g) hue = (b - r) / d + 2;
    else hue = (r - g) / d + 4;
    return [hue * 60, sat, light];
  }
  function pyMod(a, n) { var r = a % n; return r !== 0 && r < 0 ? r + n : r; } // Python's %, exactly
  function fromHsl(hue, sat, light) {
    sat = Math.max(0, Math.min(1, sat)); light = Math.max(0, Math.min(1, light));
    var q = light < 0.5 ? light * (1 + sat) : light + sat - light * sat, p = 2 * light - q;
    function channel(t) {
      t = pyMod(t, 1);
      var v = t < 1 / 6 ? p + (q - p) * 6 * t : t < 1 / 2 ? q : t < 2 / 3 ? p + (q - p) * (2 / 3 - t) * 6 : p;
      return Math.floor(v * 255 + 0.5);
    }
    var h = pyMod(hue, 360) / 360;
    return { r: channel(h + 1 / 3), g: channel(h), b: channel(h - 1 / 3), a: 1 };
  }
  function card(colors, mode) {
    var bg = parseHex(colors.background);
    if (bg.a < 1) bg = over(bg, mode === "light" ? { r: 255, g: 255, b: 255, a: 1 } : { r: 0, g: 0, b: 0, a: 1 });
    var c = parseHex(colors.surface);
    return c.a < 1 ? over(c, bg) : c;
  }
  function reach(hue, sat, light, back, minimum, up) {
    var c = fromHsl(hue, sat, light);
    for (var i = 0; i < 50; i++) {
      if (contrast(c, back) >= minimum) break;
      light = up ? Math.min(1, light + 0.02) : Math.max(0, light - 0.02);
      c = fromHsl(hue, sat, light);
    }
    return c;
  }
  function textOn(c, hue, sat) {
    var dark = fromHsl(hue, Math.min(sat, 0.6), 0.12), light = fromHsl(hue, Math.min(sat, 0.3), 0.96);
    var best = contrast(dark, c) >= contrast(light, c) ? dark : light;
    if (contrast(best, c) >= 4.5) return best;
    var black = { r: 0, g: 0, b: 0, a: 1 }, white = { r: 255, g: 255, b: 255, a: 1 };
    return contrast(black, c) >= contrast(white, c) ? black : white;
  }

  /**
   * A copy of a theme with its primary, secondary and accent colors (and their text colors) taken
   * from one color, such as the first of colorsFromImage(). Accents keep 3:1 against cards and
   * button text 4.5:1. Returns the theme unchanged if the color is not #RRGGBB.
   */
  function tint(theme, seed) {
    if (typeof seed !== "string" || !/^#[0-9A-Fa-f]{6}$/.test(seed)) return theme;
    theme = (theme && typeof theme === "object") ? theme : {};
    var base = {};
    COLOR_KEYS.forEach(function (k) {
      var v = theme.colors && theme.colors[k];
      base[k] = (typeof v === "string" && HEX.test(v)) ? v : FALLBACK.colors[k];
    });
    var mode = theme.mode === "light" ? "light" : "dark", up = mode !== "light";
    var hsl = toHsl(parseHex(seed)), hue = hsl[0], sat = hsl[1], light = hsl[2];
    var back = card(base, mode);
    if (sat >= 0.12) sat = Math.max(sat, 0.35);
    light = up ? Math.max(light, 0.55) : Math.min(light, 0.45);
    var primary = reach(hue, sat, light, back, 3.0, up);
    var accent = reach(hue, sat * 0.85, up ? Math.min(1, light + 0.2) : Math.max(0, light - 0.15), back, 3.0, up);
    var secondary = reach(hue, sat * 0.45, up ? 0.72 : 0.35, back, 3.0, up);
    base.primary = toHex(primary); base.onPrimary = toHex(textOn(primary, hue, sat));
    base.secondary = toHex(secondary); base.onSecondary = toHex(textOn(secondary, hue, sat));
    base.accent = toHex(accent);
    var out = {};
    Object.keys(theme).forEach(function (k) { out[k] = theme[k]; });
    out.colors = base;
    return out;
  }

  /**
   * The main colors of a loaded <img> (or canvas), most striking first, as #RRGGBB strings.
   * Returns [] if the picture cannot be read, for example one from another site without CORS.
   */
  function colorsFromImage(img, count) {
    count = intIn(count, 1, 12, 5);
    var size = 48, pixels;
    try {
      var canvas = document.createElement("canvas");
      canvas.width = size; canvas.height = size;
      var ctx = canvas.getContext("2d", { willReadFrequently: true });
      ctx.drawImage(img, 0, 0, size, size);
      pixels = ctx.getImageData(0, 0, size, size).data;
    } catch (e) { return []; }
    var buckets = {};
    for (var i = 0; i < pixels.length; i += 4) {
      if (pixels[i + 3] < 128) continue;
      var key = (pixels[i] >> 4) * 256 + (pixels[i + 1] >> 4) * 16 + (pixels[i + 2] >> 4);
      var b = buckets[key] || (buckets[key] = { n: 0, r: 0, g: 0, b: 0 });
      b.n++; b.r += pixels[i]; b.g += pixels[i + 1]; b.b += pixels[i + 2];
    }
    var list = Object.keys(buckets).map(function (k) {
      var b = buckets[k], c = { r: Math.round(b.r / b.n), g: Math.round(b.g / b.n), b: Math.round(b.b / b.n), a: 1 };
      var hsl = toHsl(c), score = b.n * (0.25 + hsl[1]);
      if (hsl[2] < 0.08 || hsl[2] > 0.95) score *= 0.2;
      return { c: c, hsl: hsl, score: score };
    }).sort(function (x, y) { return y.score - x.score; });
    var picked = [];
    for (var j = 0; j < list.length && picked.length < count; j++) {
      var near = picked.some(function (p) {
        var dh = Math.abs(p.hsl[0] - list[j].hsl[0]); dh = Math.min(dh, 360 - dh);
        return dh < 25 && Math.abs(p.hsl[2] - list[j].hsl[2]) < 0.2;
      });
      if (!near) picked.push(list[j]);
    }
    return picked.map(function (p) { return toHex(p.c); });
  }

  /** Turn a theme object into CSS custom properties. Returns { vars, problems }. */
  function toCssVars(theme) {
    var vars = {}, problems = [];
    theme = (theme && typeof theme === "object") ? theme : {};
    var colors = (theme.colors && typeof theme.colors === "object") ? theme.colors : {};
    COLOR_KEYS.forEach(function (key) {
      var v = colors[key];
      if (typeof v !== "string" || !HEX.test(v)) {
        if (v !== undefined) problems.push("colors." + key + " is invalid; using default");
        v = FALLBACK.colors[key];
      }
      var c = hexToCss(v);
      vars["--t-" + kebab(key)] = c.css;
      vars["--t-" + kebab(key) + "-rgb"] = c.channels;
    });
    var shape = theme.shape || {};
    var r = intIn(shape.roundness, 0, 20, FALLBACK.shape.roundness);
    var bw = intIn(shape.borderWidth, 1, 2, FALLBACK.shape.borderWidth);
    vars["--t-radius-sm"] = Math.round(r * 0.75) + "px";
    vars["--t-radius"] = r + "px";
    vars["--t-radius-md"] = Math.round(r * 1.5) + "px";
    vars["--t-radius-lg"] = r * 2 + "px";
    vars["--t-radius-xl"] = Math.round(r * 2.5) + "px";
    vars["--t-border-width"] = bw + "px";
    var typo = theme.typography || {};
    var heading = fontStack(typo.heading, "heading");
    vars["--t-font-heading"] = heading.stack;
    vars["--t-font-heading-weight"] = String(heading.weight);
    vars["--t-font-body"] = fontStack(typo.body, "body").stack;
    vars["--t-font-mono"] = fontStack(DATA.fontDefaults.mono, "mono").stack;
    var op = theme.motif && theme.motif.opacity;
    vars["--t-motif-opacity"] = (typeof op === "number" && op >= 0 && op <= 1) ? String(op) : "0.65";
    return { vars: vars, problems: problems };
  }

  /** Rebuild a motif SVG from the allowlist. Returns an <svg> element, or null if it is not allowed. */
  function sanitizeMotif(svgText, idPrefix) {
    var allow = DATA.motifAllowlist;
    if (typeof svgText !== "string" || svgText.length > allow.maxBytes) return null;
    var lowered = svgText.toLowerCase();
    if (["<!doctype", "<!entity", "<?xml-stylesheet", "javascript:", "data:"].some(function (s) { return lowered.indexOf(s) !== -1; })) return null;
    var doc = new DOMParser().parseFromString(svgText, "image/svg+xml");
    var src = doc.documentElement;
    if (!src || src.namespaceURI !== SVG_NS || src.localName !== "svg" || doc.getElementsByTagName("parsererror").length) return null;
    if (src.getAttribute("viewBox") !== allow.viewBox) return null;

    var elements = new Set(allow.elements), attrs = new Set(allow.attributes),
        paint = new Set(allow.paintAttributes), classes = new Set(allow.animationClasses);
    var prefix = (idPrefix || "m").replace(/[^A-Za-z0-9_-]/g, "") + "--";
    var count = 0, ok = true;

    function copy(node) {
      if (++count > allow.maxElements) { ok = false; return null; }
      if (node.namespaceURI !== SVG_NS || !elements.has(node.localName)) { ok = false; return null; }
      var out = document.createElementNS(SVG_NS, node.localName);
      for (var i = 0; i < node.attributes.length; i++) {
        var a = node.attributes[i], name = a.name, value = a.value;
        if (name === "xmlns") continue;
        if (a.namespaceURI || !attrs.has(name)) { ok = false; return null; }
        if (value.indexOf("url(") !== -1) {
          var m = paint.has(name) && LOCAL_URL.exec(value.trim());
          if (!m) { ok = false; return null; }
          value = "url(#" + prefix + m[1] + ")";
        }
        if (name === "id") value = prefix + value;
        if (name === "class") {
          var list = value.split(/\s+/).filter(Boolean);
          if (!list.every(function (c) { return classes.has(c); })) { ok = false; return null; }
        }
        out.setAttribute(name, value);
      }
      for (var c = node.firstChild; c; c = c.nextSibling) {
        if (c.nodeType === 1) { var child = copy(c); if (!ok) return null; out.appendChild(child); }
        else if (c.nodeType === 3 && node.localName === "text") out.appendChild(document.createTextNode(c.nodeValue));
      }
      return out;
    }

    var svg = copy(src);
    if (!ok || !svg) return null;
    svg.setAttribute("preserveAspectRatio", "xMidYMid slice");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("focusable", "false");
    return svg;
  }

  /**
   * Apply a theme.
   *   theme      parsed theme.json
   *   options.root       element that receives the CSS variables (default: <html>)
   *   options.motifSvg   text of the theme's motif.svg (optional)
   *   options.motifHost  element the motif is drawn into (optional; cleared first)
   *   options.backdropSrc   the theme's background picture (theme.backdrop.file), as a data: URL
   *                         or an address the app serves it at (optional)
   *   options.backdropHost  element the picture is drawn into (default: motifHost, under the motif)
   * Returns { problems: [...] } describing anything that was ignored.
   */
  function apply(theme, options) {
    options = options || {};
    var root = options.root || document.documentElement;
    var result = toCssVars(theme);
    Object.keys(result.vars).forEach(function (k) { root.style.setProperty(k, result.vars[k]); });
    var mode = theme && theme.mode === "light" ? "light" : "dark";
    root.setAttribute("data-tempest-mode", mode);
    root.style.colorScheme = mode;
    if (theme && typeof theme.id === "string") root.setAttribute("data-tempest-theme", theme.id);

    var host = options.motifHost;
    if (host) {
      while (host.firstChild) host.removeChild(host.firstChild);
      if (options.motifSvg) {
        var svg = sanitizeMotif(options.motifSvg, theme && theme.id);
        if (svg) { svg.classList.add("t-motif-svg"); host.appendChild(svg); }
        else result.problems.push("motif.svg was rejected by the allowlist; no background art shown");
      }
    }

    var pictureHost = options.backdropHost || host;
    if (pictureHost) {
      var wanted = theme && theme.backdrop && typeof theme.backdrop === "object";
      if (!wanted) clearBackdrop(pictureHost);
      else if (!options.backdropSrc) { clearBackdrop(pictureHost); result.problems.push("the theme has a background picture but none was given"); }
      else if (!showBackdrop(pictureHost, options.backdropSrc, theme.backdrop)) result.problems.push("the background picture address was refused");
    }
    return { problems: result.problems };
  }

  global.TempestTheme = { apply: apply, toCssVars: toCssVars, sanitizeMotif: sanitizeMotif, COLOR_KEYS: COLOR_KEYS,
    showBackdrop: showBackdrop, backdropSettings: backdropSettings, colorsFromImage: colorsFromImage,
    tint: tint, contrast: contrast };
})(window);
