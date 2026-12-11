# ruff: noqa: INP001
"""The agent benchmark's requests and verdict, offline."""

from __future__ import annotations

import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "benchmark_inference",
    Path(__file__).resolve().parents[2] / "benchmarks" / "benchmark_inference.py",
)
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def test_agent_requests_are_seeded_and_shaped():
    a, b = bench.agent_requests(50), bench.agent_requests(50)
    assert a == b and len(a) == 50
    assert all(set(r[0]) == {"user_id", "query"} and 1 <= r[0]["user_id"] <= 500 for r in a)


def test_meets_agent():
    sla = {"p99_ms": 8000, "throughput_qps": 2}
    ok = {"requests": 50, "errors": 0, "error_rate": 0.0, "p99_ms": 6000, "completed_qps": 2.0}
    assert bench.meets_agent(ok, sla)
    assert not bench.meets_agent({**ok, "p99_ms": 9000}, sla)
    assert not bench.meets_agent({**ok, "errors": 1, "error_rate": 0.02}, sla)
