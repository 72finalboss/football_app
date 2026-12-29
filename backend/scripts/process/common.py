"""What every step shares: where reports go, how they are written, and how a step fails."""

from __future__ import annotations

import json
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[2]
for _p in (BACKEND, BACKEND / "scripts"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

REPORTS = BACKEND / "reports" / "process"


class StepFailed(Exception):
    """A step found something that must be looked at before the next step may run."""


def table(header: Sequence[str], rows: Iterable[Sequence[Any]]) -> str:
    """A Markdown table; numbers get thousands separators."""

    def cell(v: Any) -> str:
        return f"{v:,}" if isinstance(v, int) and not isinstance(v, bool) else str(v).replace("|", "\\|")

    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    return "\n".join(lines + ["| " + " | ".join(cell(v) for v in r) + " |" for r in rows])


def write_report(name: str, data: dict[str, Any], markdown: str) -> None:
    """`reports/process/<name>.json` for the next steps and the notebook, `<name>.md` for people."""
    REPORTS.mkdir(parents=True, exist_ok=True)
    (REPORTS / f"{name}.json").write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    (REPORTS / f"{name}.md").write_text(markdown.strip() + "\n", encoding="utf-8", newline="\n")


def read_report(name: str) -> dict[str, Any]:
    path = REPORTS / f"{name}.json"
    if not path.exists():
        raise StepFailed(f"{path.relative_to(BACKEND).as_posix()} is missing: run the earlier steps first")
    return json.loads(path.read_text(encoding="utf-8"))
