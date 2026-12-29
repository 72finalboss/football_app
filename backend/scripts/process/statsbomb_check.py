"""The check of one StatsBomb event file. On its own so that the worker processes load nothing else."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any


def check_statsbomb_match(job: tuple[Path, str, dict[str, Any]]) -> dict[str, Any]:
    """One StatsBomb event file against its entry in the match list."""
    path, competition, m = job
    home, away = m["home_team"], m["away_team"]
    goals: Counter[int] = Counter()
    names: dict[int, str] = {}
    line_ups = no_location = 0
    for e in json.loads(path.read_bytes()):
        kind, team = e["type"]["name"], e["team"]
        names.setdefault(team["id"], team["name"])
        line_ups += kind == "Starting XI"
        if e["period"] == 5:  # shoot-out kicks are not goals
            continue
        if kind == "Shot":
            no_location += not e.get("location")
            goals[team["id"]] += e["shot"]["outcome"]["name"] == "Goal"
        goals[team["id"]] += kind == "Own Goal For"
    return {
        "case": f"{competition}, match {m['match_id']}",
        "statsbomb_score": (goals[home["home_team_id"]], goals[away["away_team_id"]]) != (m["home_score"], m["away_score"]),
        "statsbomb_team_names": names.get(home["home_team_id"]) != home["home_team_name"]
        or names.get(away["away_team_id"]) != away["away_team_name"],
        "statsbomb_line_ups": line_ups != 2,
        "statsbomb_shot_location": no_location > 0,
    }
