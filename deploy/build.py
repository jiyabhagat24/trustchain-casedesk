"""Assemble a clean folder for a public Hugging Face Space (Docker). Nothing is uploaded by this script.

Copies only the files listed here, so .env, the local database, uploaded PDFs of your own and the datasets
can never travel by accident. The public app runs with PUBLIC_DEMO=true (no uploads, no edits, no paid calls).
Run:  python deploy/build.py   then upload the contents of deploy/space.
"""
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "deploy" / "space"
TREES = ["engine", "policy", "data/cases", "data/answer_key", "data/policies", "data/fixtures", "data/rules", "web/app", ".hf/us-appeals-model-more"]
FILES = ["requirements.txt", "data/benchmark.json", "web/package.json", "web/package-lock.json", "web/next.config.mjs",
         "web/tsconfig.json", "deploy/Dockerfile", "deploy/start.sh", "deploy/README.md"]


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    for tree in TREES:
        target = OUT / tree.replace(".hf/us-appeals-model-more", "model")
        shutil.copytree(ROOT / tree, target, ignore=shutil.ignore_patterns("__pycache__", ".env*", "*.db"))
    for name in FILES:
        target = OUT / (Path(name).name if name.startswith("deploy/") else name)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, target)
    leaked = [p for p in OUT.rglob("*") if p.name.startswith(".env") or p.suffix in (".db", ".zip")]
    assert not leaked, leaked
    size = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file())
    print(f"ready: {OUT} ({size / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
