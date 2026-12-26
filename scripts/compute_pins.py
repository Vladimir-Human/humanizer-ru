#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Host-only: emit aggregate pins from a trusted immutable release archive, never path lists."""
import io
import json
import sys
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

import check_inputs as inputs


def main(argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    if args == ["--help"]:
        print("python scripts/compute_pins.py --isolated")
        return 0
    if args != ["--isolated"]:
        print("Требуется --isolated.", file=sys.stderr)
        return 2
    base = Path(__file__).resolve().parent.parent / "eval"
    try:
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            result = {}
            for scope, probes in (("outputs", False), ("parity", True)):
                result[scope], _, _, _ = inputs._archive_snapshot(
                    base, probes=probes, for_enrolment=True)
    except (Exception, SystemExit, KeyboardInterrupt):
        print("Ошибок вычисления отпечатков: 1.", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
