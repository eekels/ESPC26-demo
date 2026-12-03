"""Run all offline tests without pytest:  python tests/run_offline_tests.py

(With pytest installed, `python -m pytest tests mock_travel_api/tests -q` runs the same tests.)
"""

from __future__ import annotations

import importlib.util
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = sorted((ROOT / "tests").glob("test_*.py")) + [ROOT / "mock_travel_api" / "tests" / "test_api.py"]


def load(path: Path):
    sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location(path.stem + "_offline", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> int:
    sys.path.insert(0, str(ROOT))
    passed = failed = skipped = 0
    for path in FILES:
        module = load(path)
        for name in sorted(dir(module)):
            func = getattr(module, name)
            if not (name.startswith("test_") and callable(func)):
                continue
            label = f"{path.relative_to(ROOT)}::{name}"
            try:
                func()
                passed += 1
                print(f"PASS {label}")
            except Exception as exc:  # noqa: BLE001
                if type(exc).__name__ in {"SkipTest", "Skipped"}:
                    skipped += 1
                    print(f"SKIP {label} ({exc})")
                else:
                    failed += 1
                    print(f"FAIL {label}\n{traceback.format_exc()}")
    print(f"\n{passed} passed, {failed} failed, {skipped} skipped")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
