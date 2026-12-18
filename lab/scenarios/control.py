import argparse
import json
import subprocess
import time
from pathlib import Path

LAB = Path(__file__).resolve().parents[2] / ".lab"
FAULTS = ("hold", "sql", "downstream")


def inject(mode: str, seconds: int = 10, *, confirm: bool = False) -> None:
    control = LAB / "control"
    control.mkdir(parents=True, exist_ok=True)
    now = time.time_ns() // 1_000_000
    expiry = now + seconds * 1000 if mode != "reset" else now
    temporary = control / "next"
    temporary.write_text(f"{mode} {expiry}")
    temporary.replace(control / "current")
    with (LAB / "truth.jsonl").open("a") as log:
        print(json.dumps({"mode": mode, "start_ms": now, "expires_ms": expiry}), file=log)
    if confirm:
        # The host rename can become visible inside the VM after the first HTTP request.
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            value = subprocess.check_output(
                [
                    "docker",
                    "compose",
                    "-f",
                    str(LAB.parent / "lab/compose.yaml"),
                    "exec",
                    "-T",
                    "orders",
                    "cat",
                    "/control/current",
                ],
                text=True,
                timeout=3,
            )
            if value == f"{mode} {expiry}":
                return
            time.sleep(0.05)
        raise TimeoutError("orders did not observe control update")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=(*FAULTS, "reset"))
    parser.add_argument("--seconds", type=int, choices=range(1, 61), default=10, metavar="1..60")
    args = parser.parse_args()
    inject(args.mode, args.seconds)
