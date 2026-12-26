"""Source-checkout entry; all imports and resources belong to the action."""
import runpy
import sys
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[1]
    sys.dont_write_bytecode = True
    cli = runpy.run_path(str(root / "packaging" / "humanizer_ru_tools" / "lint_paths.py"))
    sources = root / "skills" / "humanizer-ru" / "scripts"
    sys.path.insert(0, str(sources))
    try:
        return cli["main"](source_scripts=sources)
    finally:
        sys.path.pop(0)


if __name__ == "__main__":
    raise SystemExit(main())
