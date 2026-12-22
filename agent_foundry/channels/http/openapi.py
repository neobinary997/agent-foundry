import json
from pathlib import Path

from .routes import build_api


def main() -> None:
    schema = build_api().openapi()
    target = Path(__file__).with_suffix(".json")
    target.write_text(json.dumps(schema, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
