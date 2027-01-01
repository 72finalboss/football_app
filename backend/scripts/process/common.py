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
    write_markdown(name, markdown)


def write_markdown(name: str, text: str, vi: bool = False) -> None:
    """One language of a report; its first line links the other one (step 7 writes the Vietnamese files)."""
    path, links = (f"{name}.vi.md", f"**Tiếng Việt** · [English]({name}.md)") if vi else (f"{name}.md", f"[Tiếng Việt]({name}.vi.md) · **English**")
    (REPORTS / path).write_text(f"{links}\n\n{text.strip()}\n", encoding="utf-8", newline="\n")


def read_report(name: str) -> dict[str, Any]:
    path = REPORTS / f"{name}.json"
    if not path.exists():
        raise StepFailed(f"{path.relative_to(BACKEND).as_posix()} is missing: run the earlier steps first")
    return json.loads(path.read_text(encoding="utf-8"))
