#!/usr/bin/env python3
"""ClusterFuzzLite / Atheris fuzz target for Desktop Control Nexus security parsers."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from nexus_entitlement import (
    EntitlementDenied,
    check_classroom_command_safety,
    verify_academic_email,
    verify_corporate_email,
)
from nexus_updater import UpdateDenied, version_tuple


def TestOneInput(data: bytes) -> None:
    text = data.decode("utf-8", errors="ignore")
    try:
        verify_academic_email(text)
    except (EntitlementDenied, ValueError):
        pass
    try:
        verify_corporate_email(text, text[:32])
    except (EntitlementDenied, ValueError):
        pass
    try:
        check_classroom_command_safety(text)
    except (EntitlementDenied, ValueError):
        pass
    try:
        version_tuple(text)
    except (UpdateDenied, EntitlementDenied, ValueError):
        pass


def main() -> None:
    try:
        import atheris  # type: ignore[import-not-found]
        atheris.Setup(sys.argv, TestOneInput)
        atheris.Fuzz()
    except ImportError:
        # Local deterministic 2000-iteration fuzz training when Atheris is not installed
        import random
        rng = random.Random(20261209)
        alphabet = "abcdefghijklmnopqrstuvwxyz0123456789@.-_/\\:;|$`\"' \n\t\x00"
        for _ in range(2000):
            n = rng.randint(0, 120)
            sample = "".join(rng.choice(alphabet) for _ in range(n)).encode("utf-8", errors="ignore")
            TestOneInput(sample)
        print("LOCAL_FUZZ_TRAINING_2000_ITERS_PASS")


if __name__ == "__main__":
    main()
