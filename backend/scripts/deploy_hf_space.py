"""Publish the backend as a Hugging Face Docker Space: free CPU hardware (2 vCPU, 16 GB RAM), HTTPS and WebSockets.

    pip install huggingface_hub httpx
    hf auth login                                   # or HF_TOKEN=<write token> in the environment
    python scripts/deploy_hf_space.py <owner>/<space> [--wait]

Uploads only what the image needs (Dockerfile, requirements.txt, app/) plus the Space card, removes files an earlier
deploy left behind, and prints the public URL. With --wait it follows the build and exits non-zero unless the new
version comes up and answers /api/v1/health. FOOTBALL_DATA_API_TOKEN / FOOTBALL_API_KEY found in the environment are
stored as Space secrets. The GitHub workflow deploy-backend.yml runs this on every push to main.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

import httpx
from huggingface_hub import HfApi

BACKEND = Path(__file__).resolve().parents[1]
SECRETS = ("FOOTBALL_DATA_API_TOKEN", "FOOTBALL_API_KEY")
FAILED = {"BUILD_ERROR", "RUNTIME_ERROR", "CONFIG_ERROR", "NO_APP_FILE"}
SPACE_CARD = """---
title: LiveProb Football API
emoji: ⚽
colorFrom: green
colorTo: gray
sdk: docker
app_port: 8000
pinned: false
---

FastAPI backend of [football_app](https://github.com/72finalboss/football_app): live win probabilities and exact
scoreline forecasts. API docs at `/docs`, health at `/api/v1/health`. Deployed by `backend/scripts/deploy_hf_space.py`.
"""


def stage(dst: Path) -> None:
    for name in ("Dockerfile", ".dockerignore", "requirements.txt"):
        shutil.copy2(BACKEND / name, dst / name)
    shutil.copytree(BACKEND / "app", dst / "app", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (dst / "README.md").write_text(SPACE_CARD, encoding="utf-8")


def space_url(api: HfApi, repo_id: str) -> str:
    host = api.space_info(repo_id).host
    if host:
        return host
    return "https://" + repo_id.replace("/", "-").replace("_", "-").replace(".", "-").lower() + ".hf.space"


def wait_until_healthy(api: HfApi, repo_id: str, url: str, timeout_s: float = 1500.0) -> bool:
    """True once the new build runs and answers /api/v1/health. The stage still reads RUNNING (the old version) for a
    moment after an upload, so health counts only after a build was seen, or after 90 s (an upload that changed
    nothing does not rebuild)."""
    start = time.monotonic()
    seen_build, last = False, None
    while time.monotonic() - start < timeout_s:
        st = str(api.get_space_runtime(repo_id).stage)
        if st != last:
            print(f"space stage: {st}", flush=True)
            last = st
        if st in FAILED:
            return False
        if st != "RUNNING":
            seen_build = True
        elif seen_build or time.monotonic() - start > 90:
            try:
                res = httpx.get(f"{url}/api/v1/health", timeout=30)
                if res.status_code == 200:
                    print(res.json(), flush=True)
                    return True
            except httpx.HTTPError:
                pass
        time.sleep(15)
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("space", help="<owner>/<space name>, e.g. yourname/liveprob-api")
    parser.add_argument("--wait", action="store_true", help="follow the build until the server answers")
    args = parser.parse_args()

    api = HfApi()  # token: HF_TOKEN or the one saved by `hf auth login`
    api.create_repo(args.space, repo_type="space", space_sdk="docker", exist_ok=True)
    for key in SECRETS:
        if os.environ.get(key):
            api.add_space_secret(args.space, key, os.environ[key])
    sha = os.environ.get("GITHUB_SHA", "")[:7]
    with tempfile.TemporaryDirectory() as tmp:
        stage(Path(tmp))
        api.upload_folder(
            repo_id=args.space,
            repo_type="space",
            folder_path=tmp,
            delete_patterns="*",  # mirror: drop files removed from backend/ (.gitattributes is always kept)
            commit_message=f"Deploy backend {sha}".strip(),
        )
    url = space_url(api, args.space)
    print(f"Backend URL: {url}  (docs: {url}/docs)", flush=True)
    if args.wait and not wait_until_healthy(api, args.space, url):
        print(f"The Space did not come up: see https://huggingface.co/spaces/{args.space}?logs=build", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
