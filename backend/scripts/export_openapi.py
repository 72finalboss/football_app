"""Write the backend's OpenAPI schema to `frontend/openapi.json`, the source of the generated TS types.

Run after changing any API schema or route, then regenerate the types:
    python scripts/export_openapi.py
    cd ../frontend && npm run gen:types

`--check` exits 1 when the committed file differs from what the app generates (CI runs it).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.main import app  # noqa: E402

OPENAPI_PATH = BACKEND.parent / "frontend/openapi.json"


def render() -> str:
    return json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="fail if the committed file is stale")
    args = parser.parse_args()

    text = render()
    if args.check:
        committed = OPENAPI_PATH.read_text(encoding="utf-8") if OPENAPI_PATH.exists() else ""
        if committed != text:
            sys.exit(
                f"{OPENAPI_PATH.name} is stale: run `python scripts/export_openapi.py` and "
                "`npm run gen:types` in frontend/, then commit both files"
            )
        print(f"{OPENAPI_PATH.name} is up to date")
        return
    OPENAPI_PATH.write_text(text, encoding="utf-8", newline="\n")
    print(f"Wrote {OPENAPI_PATH.relative_to(BACKEND.parent)}")


if __name__ == "__main__":
    main()
