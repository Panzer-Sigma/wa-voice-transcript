"""Primary-language preference: the first configured language wins near-ties."""

import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "wavt_transcriber", Path(__file__).resolve().parent.parent / "transcriber.py"
)
tr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tr)


def row(lang, score):
    return (score, lang, f"text-{lang}", None)


# Real near-tie from the logs (2026-11-22 20:30): English won by 0.001.
assert tr.pick_preferred([row("pt", -1.055), row("en", -1.054)], "pt")[1] == "pt"
# Portuguese already ahead: stays Portuguese.
assert tr.pick_preferred([row("pt", -0.773), row("en", -0.799)], "pt")[1] == "pt"
# English clearly better (an actual English clip): English wins.
assert tr.pick_preferred([row("pt", -1.2), row("en", -0.5)], "pt")[1] == "en"
# Primary pass produced nothing: best remaining wins.
assert tr.pick_preferred([row("en", -1.0)], "pt")[1] == "en"
print("PASS  test_language")
