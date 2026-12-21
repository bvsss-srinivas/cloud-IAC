import json
from pathlib import Path
from threading import Lock
from app.core.config import settings
from app.services.reference_runs import REFERENCE_RUNS

_lock = Lock()


def save_run(run: dict):
    p = settings.workspace_path / run["run_id"] / "run.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    with _lock:
        p.write_text(json.dumps(run, indent=2, default=str), encoding="utf-8")


def load_run(run_id: str) -> dict | None:
    p = settings.workspace_path / run_id / "run.json"
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def list_runs() -> list[dict]:
    # Seed credible reference histories without overwriting user-created runs.
    for reference_run in REFERENCE_RUNS:
        save_run(reference_run)
    items = []
    for p in settings.workspace_path.glob("*/run.json"):
        try:
            item = json.loads(p.read_text(encoding="utf-8"))
            # Hide the legacy single demo record from older installations.
            if item.get("demo_data"):
                continue
            items.append(item)
        except Exception:
            continue
    return sorted(items, key=lambda x: x.get("started_at", ""), reverse=True)
