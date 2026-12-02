#!/usr/bin/python3
"""Export a standalone design preview from the shared synthetic data model."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from footy_widget.demo import PLAYERS
from footy_widget.domain import Engine


def export(destination=None):
    engine = Engine()
    try:
        state = engine.snapshot()
    finally:
        engine.store.close()
    state["players"] = PLAYERS
    # Keep data inside an inert JSON element, including if future sample strings contain HTML.
    seed = json.dumps(state, ensure_ascii=False).replace("<", "\\u003c")
    document = (ROOT / "data/preview.html").read_text().replace("__FOOTY_SEED__", seed)
    target = destination or ROOT / "docs/preview.html"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(document)
    print(f"Exported standalone design preview: {target}")


if __name__ == "__main__":
    export()
