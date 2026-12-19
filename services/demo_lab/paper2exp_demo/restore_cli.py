from __future__ import annotations

import json
import sys

from .benchmark import run_experiment


def main() -> int:
    if len(sys.argv) < 4:
        print("usage: python -m paper2exp_demo.restore_cli VARIANT DATASET SEED", file=sys.stderr)
        return 2
    try:
        result = run_experiment(sys.argv[1], sys.argv[2], int(sys.argv[3]))
    except Exception as exc:  # small CLI surface
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
