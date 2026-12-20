/* Tempest theme web adapter (schema version 1).
 *
 * Load order in an app's page:
 *   <link rel="stylesheet" href=".../web/fonts.css">
 *   <link rel="stylesheet" href=".../web/tempest-theme.css">
 *   <link rel="stylesheet" href=".../motifs/animations.css">
 *   <script src=".../web/tempest-theme.data.js"></script>
 *   <script src=".../web/tempest-theme.js"></script>
 *
 * Then:  TempestTheme.apply(themeJson, { motifSvg: "<svg ...>", motifHost: element })
 *
 * Themes are data. Nothing in a theme is executed: colors are checked against a strict
 * pattern, fonts must be bundled ids, and the motif SVG is rebuilt from an allowlist.
 * Any invalid value falls back to the Default theme's value instead of breaking the page.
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
    return { problems: result.problems };
  }

  global.TempestTheme = { apply: apply, toCssVars: toCssVars, sanitizeMotif: sanitizeMotif, COLOR_KEYS: COLOR_KEYS };
})(window);
