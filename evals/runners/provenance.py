"""Record the actual local lab build, including uncommitted collection code."""

import hashlib
import json
import subprocess
from pathlib import Path


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def record_source(directory: Path) -> None:
    files = [
        "evals/runners/capture.py",
        "lab/loadtest/orders.py",
        "lab/scenarios/control.py",
        "lab/order-service/target/orders-1.0.jar",
        "apps/backend/src/opspilot/diagnosis/lab.py",
        "apps/backend/src/opspilot/diagnosis/conversion.py",
        "evals/scoring/contracts.py",
        "uv.lock",
    ]
    images = subprocess.check_output(
        [
            "docker",
            "inspect",
            "--format",
            "{{.Name}} {{.Config.Image}} {{.Image}}",
            "opspilot-lab-orders-1",
            "opspilot-alerting-lab-alerts-1",
            "opspilot-lab-loki-1",
        ],
        text=True,
        timeout=5,
    )
    source = {
        "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "sha256": {p: digest(Path(p)) for p in files},
        "images": images.splitlines(),
        "ports": {"orders": 18080, "prometheus": 29090, "loki": 13100},
        "command": "uv run --locked --no-env-file -m evals.runners.capture --allow-dev",
    }
    path = directory / "provenance.json"
    if path.exists():
        if json.loads(path.read_text()) != source:
            raise ValueError("capture source changed")
        return
    with path.open("x") as f:
        json.dump(source, f, indent=2)
