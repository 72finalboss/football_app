"""Step 1: where every raw file came from, on what terms, and whether the files on disk are still the recorded ones.

The raw files themselves are not in the repository (`backend/.statsbomb_cache/` and `backend/.espn_replay_cache/` are
git-ignored). Their record is:
- `backend/data_manifest.json`: one entry per source (address, terms, number of files, dates, version);
- `backend/data_manifest.sha256`: the SHA-256 of every file, in `sha256sum` format.

`run` compares the disk with the record and fails on any difference. `record` rewrites the record after a deliberate
change of data; for sources kept on GitHub it also finds the newest commit that holds exactly our files.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import httpx

from process.common import BACKEND, StepFailed, table, write_report

MANIFEST = BACKEND / "data_manifest.json"
CHECKSUMS = BACKEND / "data_manifest.sha256"
CACHE = ".statsbomb_cache"
TERMS_READ = "2026-12-28"


@dataclass(frozen=True)
class Source:
    key: str
    name: str
    url: str
    folders: tuple[str, ...]  # relative to backend/
    used_for: str
    terms: str
    terms_url: str
    in_repo: str
    github: str | None = None  # owner/repo, when the files are kept on GitHub
    repo_path: Callable[[str], str] | None = None  # path below the source's folder -> path in that repository


def _season_folder(name: str) -> str:
    """'2010-11-en.1.json' -> '2010-11/en.1.json', '2025-mls.json' -> '2025/mls.json' (one folder per season)."""
    return re.sub(r"^(\d{4}(?:-\d\d)?)-", r"\1/", name)


SOURCES: tuple[Source, ...] = (
    Source(
        key="football_data",
        name="football-data.co.uk league results",
        url="https://www.football-data.co.uk/mmz4281/{season}/{division}.csv and /new/{country}.csv",
        folders=(f"{CACHE}/football_data",),
        used_for="Pre-match model: results, shot counts and (as a benchmark only) closing odds; the app's club ratings",
        terms='States no licence. data.php says "its use is intended for private individuals only, NOT commerical or data '
        'training products using automated bots/scrapers/AI" and "All data provided by Football-Data are made available '
        'for the purposes of league match prediction only."',
        terms_url="https://www.football-data.co.uk/data.php",
        in_repo="No raw files; only totals, ratings and scores computed from them",
    ),
    Source(
        key="new_matches",
        name="football-data.co.uk, matches after the dataset ends",
        url="https://www.football-data.co.uk/mmz4281/2627/{division}.csv and /new/{country}.csv, downloaded by hand",
        folders=(f"{CACHE}/new_matches_2026_27",),
        used_for="Confirming finished models on matches no choice has seen (`predict_new_matches.py`)",
        terms="As above",
        terms_url="https://www.football-data.co.uk/data.php",
        in_repo="No raw files; only scores",
    ),
    Source(
        key="statsbomb",
        name="Hudl / StatsBomb Open Data",
        url="https://raw.githubusercontent.com/hudl/open-data/master/data/",
        folders=(f"{CACHE}/competitions.json", f"{CACHE}/matches", f"{CACHE}/events", f"{CACHE}/lineups"),
        used_for="Live model: goals, shots with positions, cards and substitutions by minute",
        terms="StatsBomb Public Data User Agreement: for analysis and research. The user may not \"edit, distort, distribute, "
        'reproduce, sell or in any way provide the data to any external or third party" (1.2.1) or commercially exploit it '
        "(1.2.2), and must accredit published analysis with the StatsBomb logo (1.4)",
        terms_url="https://github.com/hudl/open-data/blob/master/LICENSE.pdf",
        in_repo="Five matches converted for the app (`app/data/statsbomb_bundled/`) and one test file",
        github="hudl/open-data",
        repo_path=lambda p: f"data/{p}",
    ),
    Source(
        key="international",
        name="martj42 international results",
        url="https://raw.githubusercontent.com/martj42/international_results/{commit}/results.csv and shootouts.csv",
        folders=(f"{CACHE}/international_results",),
        used_for="The app's national-team ratings and the shoot-out first-kicker rate",
        terms="CC0 1.0 (public domain)",
        terms_url="https://github.com/martj42/international_results/blob/master/LICENSE",
        in_repo="No raw files",
        github="martj42/international_results",
        repo_path=lambda p: p.rsplit("-", 1)[0] + ".csv",
    ),
    Source(
        key="openfootball_leagues",
        name="openfootball football.json",
        url="https://raw.githubusercontent.com/openfootball/football.json/master/{season}/{league}.json",
        folders=(f"{CACHE}/openfootball",),
        used_for="Live model: goal minutes of league matches",
        terms="CC0 1.0 (public domain)",
        terms_url="https://github.com/openfootball/football.json",
        in_repo="No raw files",
        github="openfootball/football.json",
        repo_path=_season_folder,
    ),
    Source(
        key="openfootball_cups",
        name="openfootball champions-league",
        url="https://raw.githubusercontent.com/openfootball/champions-league/master/{season}/{cup}.txt",
        folders=(f"{CACHE}/openfootball_cups",),
        used_for="Club ratings: European cup results, which link the national leagues",
        terms="CC0 1.0 (public domain)",
        terms_url="https://github.com/openfootball/champions-league",
        in_repo="No raw files",
        github="openfootball/champions-league",
        repo_path=_season_folder,
    ),
    Source(
        key="espn",
        name="ESPN monthly scoreboards",
        url="https://site.api.espn.com/apis/site/v2/sports/soccer/{competition}/scoreboard?dates={month}",
        folders=(".espn_replay_cache",),
        used_for="Live model: stoppage-time table, goal timing and the feed replay",
        terms="An undocumented public address with no licence statement. Disney's general terms bar automated extraction and "
        "non-personal use; whether they cover this address was not confirmed",
        terms_url="https://disneytermsofuse.com/english/",
        in_repo="No raw files",
    ),
)


def source_files(src: Source, root: Path = BACKEND) -> tuple[list[Path], int]:
    """(data files, number of `.missing` markers: addresses that answered "not found")."""
    found: list[Path] = []
    for folder in src.folders:
        path = root / folder
        found += [path] if path.is_file() else [p for p in path.rglob("*") if p.is_file()]
    return sorted(p for p in found if p.suffix != ".missing"), sum(p.suffix == ".missing" for p in found)


def _sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def checksums(root: Path = BACKEND) -> dict[str, dict[str, str]]:
    """source key -> {path relative to backend/: SHA-256}."""
    with ThreadPoolExecutor(4) as pool:
        out = {}
        for src in SOURCES:
            files, _ = source_files(src, root)
            out[src.key] = dict(zip((p.relative_to(root).as_posix() for p in files), pool.map(_sha256, files), strict=True))
    return out


def fingerprint(sums: dict[str, str]) -> str:
    """One checksum for a whole source: of its sorted `path checksum` lines."""
    return hashlib.sha256("".join(f"{v}  {k}\n" for k, v in sorted(sums.items())).encode()).hexdigest()


def disk_version(key: str) -> str:
    """The first characters of a source's fingerprint, from the files as they are on disk now."""
    src = next(s for s in SOURCES if s.key == key)
    return fingerprint({p.relative_to(BACKEND).as_posix(): _sha256(p) for p in source_files(src)[0]})[:12]


def _blob_sha1(path: Path) -> str:
    data = path.read_bytes()
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()  # how git names a file's content


def find_commit(src: Source, client: httpx.Client, max_commits: int = 30) -> dict[str, str] | None:
    """The newest commit of the source's GitHub repository that holds exactly our files, or None."""
    assert src.github and src.repo_path
    base = f"https://api.github.com/repos/{src.github}"
    files, _ = source_files(src)
    top = BACKEND / CACHE if len(src.folders) > 1 else BACKEND / src.folders[0]
    ours = {src.repo_path(p.relative_to(top).as_posix()): _blob_sha1(p) for p in files}
    commits = client.get(f"{base}/commits", params={"per_page": max_commits}).raise_for_status().json()
    for c in commits:
        tree = client.get(f"{base}/git/trees/{c['sha']}", params={"recursive": 1}).raise_for_status().json()["tree"]
        theirs = {t["path"]: t["sha"] for t in tree}
        if all(theirs.get(k) == v for k, v in ours.items()):
            return {"commit": c["sha"], "commit_date": c["commit"]["committer"]["date"][:10]}
    return None


def record() -> dict[str, Any]:
    """Rewrite the record from the files on disk (after a deliberate change of data)."""
    sums = checksums()
    entries: dict[str, Any] = {}
    with httpx.Client(timeout=60.0, follow_redirects=True) as client:
        for src in SOURCES:
            files, not_published = source_files(src)
            if not files:
                raise StepFailed(f"no files on disk for {src.name}: {', '.join(src.folders)}")
            days = sorted(date.fromtimestamp(p.stat().st_mtime).isoformat() for p in files)
            entries[src.key] = {
                "name": src.name, "url": src.url, "used_for": src.used_for,
                "terms": src.terms, "terms_url": src.terms_url, "terms_read": TERMS_READ, "in_this_repository": src.in_repo,
                "files": len(files), "bytes": sum(p.stat().st_size for p in files), "addresses_not_found": not_published,
                "file_dates": [days[0], days[-1]], "sha256": fingerprint(sums[src.key]),
                **({"github": src.github, "version": find_commit(src, client)} if src.github else {}),
            }  # fmt: skip
    manifest = {
        "about": "Record of the raw data. The files are not in the repository; `python scripts/ml_process.py sources` compares "
        "them with this record. File dates are the dates on the project's computer: the download itself was not logged.",
        "sources": entries,
    }
    MANIFEST.write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    lines = [f"{v}  {k}\n" for group in sums.values() for k, v in sorted(group.items())]
    CHECKSUMS.write_text("".join(lines), encoding="utf-8", newline="\n")
    return manifest


def load_manifest() -> dict[str, Any]:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def differences(recorded: dict[str, str], found: dict[str, str]) -> dict[str, list[str]]:
    return {
        "missing": sorted(recorded.keys() - found.keys()),
        "changed": sorted(k for k in recorded.keys() & found.keys() if recorded[k] != found[k]),
        "not in the record": sorted(found.keys() - recorded.keys()),
    }


def run() -> None:
    manifest = load_manifest()
    recorded = {k: v for v, k in (line.rstrip("\n").split("  ", 1) for line in CHECKSUMS.open(encoding="utf-8"))}
    found = {k: v for group in checksums().values() for k, v in group.items()}
    diff = differences(recorded, found)
    if any(diff.values()):
        detail = "; ".join(f"{len(v):,} {k} (first: {v[0]})" for k, v in diff.items() if v)
        raise StepFailed(
            f"the raw data differs from data_manifest.sha256: {detail}. Restore the files, or, if the change is deliberate, "
            "run `python scripts/ml_process.py sources --record`"
        )
    src = manifest["sources"]
    md = f"""# Step 1: data sources

Generated by `scripts/ml_process.py`. All {len(recorded):,} raw files match the record in `data_manifest.sha256`.

{table(["Source", "Used for", "Files", "MB", "File dates", "Version"], [
    [e["name"], e["used_for"], e["files"], round(e["bytes"] / 1e6), " to ".join(dict.fromkeys(e["file_dates"])),
     f"`{e['github']}` at `{e['version']['commit'][:10]}` ({e['version']['commit_date']})" if e.get("version") else "checksums only"]
    for e in src.values()])}

- **File dates** are the dates on the project's computer. The downloads were not logged when they were made.
- **Version**: the newest GitHub commit that holds exactly our files, found by comparing git's own checksums. The other
  sources publish no versions, so our checksums are the only record.
- Addresses that answered "not found": {", ".join(f"{e['name']} {e['addresses_not_found']}" for e in src.values() if e["addresses_not_found"])}
  (seasons or cups the source does not have).

## Terms of use

Read on {TERMS_READ}. This is a reading of the pages, not legal advice.

{table(["Source", "What the source says", "Where", "What this repository contains"], [
    [e["name"], e["terms"], f"[link]({e['terms_url']})", e["in_this_repository"]] for e in src.values()])}
"""
    write_report("1_sources", {"files": len(recorded), "sources": src}, md)
    print(f"  {len(recorded):,} raw files match the record")
