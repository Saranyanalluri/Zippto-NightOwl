"""Replay two clean analytical builds and compare them to published outputs."""

import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

from .dashboard_data import protected_hashes
from .verify_answers import DATASET, ROOT, source_hashes


STAGES = (
    "audit_data_quality", "clean_data", "run_financials", "run_questions",
    "verify_answers", "run_experiment", "run_retention", "run_profitability", "generate_visualizations",
)


def checksum(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def integrity():
    files = {PureWindowsPath(name).as_posix(): value for name, value in protected_hashes(ROOT).items()}
    current = {"sources": source_hashes(ROOT), "protected": files}
    evidence = ROOT / "reports/final_validation.json"
    if evidence.is_file():
        recorded = json.loads(evidence.read_text(encoding="utf-8"))["integrity"]
        if current != recorded:
            raise ValueError("Source or protected SHA-256 differs from the release record")
    return current


def rebuild(root):
    for directory in (DATASET, "scripts", "sql"):
        shutil.copytree(ROOT / directory, root / directory, ignore=shutil.ignore_patterns("__pycache__"))
    for filename in ("Core requirements.txt", "The 12 business questions.txt", "docs/DATASET_INVENTORY.md"):
        destination = root / filename
        destination.parent.mkdir(exist_ok=True)
        shutil.copy2(ROOT / filename, destination)
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    for stage in STAGES:
        result = subprocess.run([sys.executable, f"scripts/{stage}.py"], cwd=root, env=env,
                                capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
        if result.returncode:
            raise ValueError(f"{stage} failed in the isolated build:\n{result.stdout}\n{result.stderr}")
    summary = json.loads((root / "reports/verification_results.json").read_text(encoding="utf-8"))["summary"]
    if summary["matched_questions"] != 12 or summary["detected_mutations"] != summary["mutations"]:
        raise ValueError("Independent verification or mutation detection was incomplete")
    # Chromium PNG encoding can vary by renderer. Exact analytical and HTML
    # comparisons use the underlying data and figures, with PNGs checked by inventory.
    pngs = list((root / "assets/charts").glob("*.png"))
    if len(pngs) != 6 or any(path.stat().st_size == 0 for path in pngs):
        raise ValueError("Six regenerated chart PNGs are required. Set CHROME_PATH to local Chromium if needed.")
    files = {path.relative_to(root).as_posix(): checksum(path) for directory in ("processed", "reports", "assets")
             for path in (root / directory).rglob("*") if path.is_file() and path.suffix != ".png"}
    return files, summary


def verify():
    started = perf_counter()
    before = integrity()
    with TemporaryDirectory(prefix="zippto-release-") as temporary:
        first, summary = rebuild(Path(temporary) / "first")
        second, other = rebuild(Path(temporary) / "second")
        published = {name: checksum(ROOT / name) for name in first}
    if first != second or summary != other:
        differences = sorted(name for name in first.keys() | second.keys() if first.get(name) != second.get(name))
        raise ValueError(f"Isolated builds differ: {differences}")
    if first != published:
        differences = sorted(name for name in first if first[name] != published[name])
        raise ValueError(f"Isolated build differs from publication: {differences}")
    if integrity() != before:
        raise ValueError("Source or protected file changed during the verification")
    return {"integrity": before, "isolated_runs": 2, "outputs_matched": len(first),
            "verification": summary, "seconds": round(perf_counter() - started, 2)}


if __name__ == "__main__":
    try:
        print(json.dumps(verify(), indent=2))
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from error
