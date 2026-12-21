import argparse

from .bootstrap import StorageBackend, StorageUnavailable, start


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m agent_foundry", allow_abbrev=False)
    parser.add_argument("--storage", required=True, choices=list(StorageBackend))
    args = parser.parse_args()
    try:
        start(StorageBackend(args.storage))
    except StorageUnavailable as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
