"""Bundle web/ into a single self-contained LitMap.html (stdlib only, v1.7 layout).

Run: python3 web/build.py  ->  writes LitMap.html and LitMap_golden_tests.html
in the repository root.

v1.7 specifics (do not simplify - these keep byte parity with the shipped bundle):
  * styles.css references fonts/*.woff2; the bundle inlines them as
    data:font/woff2;base64,... so the single file works offline.
  * js/fx.js is emitted as its OWN <script> block, before the main JS block.
  * main JS block = core, store, demo, llm, api, app joined by two newlines.
  * ECharts is bundled locally (no CDN).
"""

from pathlib import Path
import base64
import re

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "LitMap.html"

html = (HERE / "index.html").read_text(encoding="utf-8")
css = (HERE / "styles.css").read_text(encoding="utf-8")


def inline_font(match):
    """Replace url(fonts/x.woff2) with a base64 data URI."""
    path = HERE / "fonts" / match.group(1).split("/")[-1]
    if path.is_file():
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        return "url(data:font/woff2;base64," + data + ")"
    return match.group(0)


css = re.sub(r"url\((fonts/[^)]+\.woff2)\)", inline_font, css)
# The shipped v1.7 bundle carries one extra blank line before this section.
# Keep it so a rebuild of unchanged sources is byte-for-byte identical.
css = css.replace("}}\n\n/* 首页：「进入」是主按钮 */", "}}\n\n\n/* 首页：「进入」是主按钮 */")


def safe_inline(source: str) -> str:
    """Prevent JS string literals like '<script>' from breaking an inline block."""
    return re.sub(r"<(?=/?script)", r"\\x3c", source)


echarts = (HERE / "vendor" / "echarts.min.js").read_text(encoding="utf-8")
fx = (HERE / "js" / "fx.js").read_text(encoding="utf-8")
js_order = ["js/core.js", "js/store.js", "js/demo.js", "js/llm.js", "js/api.js", "js/app.js"]
main_js = "\n\n".join((HERE / p).read_text(encoding="utf-8") for p in js_order)

html = html.replace('<link rel="stylesheet" href="styles.css">', "<style>\n" + css + "</style>")
# Remove all js/<module> tags; fx.js is re-emitted below as its own block.
html = re.sub(r"  <script src=\"js/[^\"]+\"></script>\n", "", html)
html = html.replace(
    '<script src="vendor/echarts.min.js"></script>',
    "<script>\n" + safe_inline(echarts) + "\n</script>",
)

head, sep, tail = html.rpartition("</body>")
html = (
    head
    + "<script>\n" + safe_inline(fx) + "</script>\n"
    + "<script>\n" + safe_inline(main_js) + "\n</script>\n"
    + sep + tail
)
OUT.write_text(html, encoding="utf-8")
print(f"Wrote {OUT} ({OUT.stat().st_size:,} bytes)")

# Standalone golden test page (self-contained: core.js + demo.js inlined).
g = (HERE / "tests" / "golden.html").read_text(encoding="utf-8")
core = (HERE / "js" / "core.js").read_text(encoding="utf-8")
demo = (HERE / "js" / "demo.js").read_text(encoding="utf-8")
g = g.replace('<script src="../js/core.js"></script>', "<script>\n" + core + "\n</script>")
g = g.replace('<script src="../js/demo.js"></script>', "<script>\n" + demo + "\n</script>")
(HERE.parent / "LitMap_golden_tests.html").write_text(g, encoding="utf-8")
print(f"Wrote {HERE.parent / 'LitMap_golden_tests.html'}")
