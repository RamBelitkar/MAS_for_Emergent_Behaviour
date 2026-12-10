"""Seeded random-number streams.

All randomness in the simulation comes from generators derived here, never from the
stdlib ``random`` module or ``np.random.*`` functions (enforced by ruff S311/NPY002).
Each purpose gets an independent stream: ``make_rng(run_seed, "town-a", "agent-town-a-001", "scheduler")``.
See docs/07-operations/README_REPRODUCIBILITY.md §4.
"""

from __future__ import annotations

import hashlib

import numpy as np


def derive_seed(run_seed: int, *parts: str | int) -> int:
    """Stable 64-bit seed from the run seed and a path of names."""
    h = hashlib.sha256(str(run_seed).encode())
    for part in parts:
        h.update(b"\x1f")
        h.update(str(part).encode())
    return int.from_bytes(h.digest()[:8], "big")


def make_rng(run_seed: int, *parts: str | int) -> np.random.Generator:
    """Independent PCG64 generator for one purpose."""
    return np.random.Generator(np.random.PCG64(derive_seed(run_seed, *parts)))
