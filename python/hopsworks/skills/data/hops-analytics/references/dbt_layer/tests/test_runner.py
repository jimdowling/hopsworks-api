"""run_layer.py without a cluster: the window, the settings, the tables of a job, the schema check, the limit and the types."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest
import run_layer as rs
import yaml


WINDOW = {
    "HOPS_START_TIME": "2026-12-12T09:00:00Z",
    "HOPS_END_TIME": "2026-12-12T10:00:00Z",
}


def test_a_scheduled_run_has_more_arguments_and_an_unknown_one_fails():
    fired = ["-start_time", "2026-12-12T10:00:00Z", "-end_time", "x"]
    assert rs.parse_args(["--cadence", "hourly", *fired]).cadence == "hourly"
    with pytest.raises(SystemExit):
        rs.parse_args(["--cadence", "hourly", "--bogus"])


def test_the_read_starts_a_lookback_before_the_window():
    window, read = rs.read_window(WINDOW, timedelta(hours=1))
    assert window == (datetime(2026, 12, 12, 9), datetime(2026, 12, 12, 10))
    assert read == (datetime(2026, 12, 12, 8), datetime(2026, 12, 12, 10))
    assert rs.read_window({}, timedelta(hours=1)) == (None, None)


@pytest.mark.parametrize(
    ("lookback", "hourly", "daily"),
    [
        ("interval", timedelta(hours=1), timedelta(days=1)),
        ("0", timedelta(0), timedelta(0)),
        (0, timedelta(0), timedelta(0)),
        ("7d", timedelta(days=7), timedelta(days=7)),
        ({"hourly": "2h"}, timedelta(hours=2), timedelta(0)),
    ],
)
def test_lookback_for_the_layer_or_per_cadence(lookback, hourly, daily):
    spec = {"late_data": {"lookback": lookback}}
    assert rs.lookback_for(spec, "hourly") == hourly
    assert rs.lookback_for(spec, "daily") == daily


def test_a_job_writes_the_tables_of_its_cadence_in_the_order_listed():
    outputs = {
        "jobs": [{"cadence": "daily", "tables": ["b", "a"]}],
        "tables": [{"name": "a"}, {"name": "b"}],
    }
    assert [t["name"] for t in rs.cadence_tables(outputs, "daily")] == ["b", "a"]
    with pytest.raises(SystemExit):
        rs.cadence_tables(outputs, "hourly")


def test_a_jobs_own_lookback_comes_first_and_a_mart_reads_an_interval_by_default():
    silver = {"layer": {"kind": "silver"}, "late_data": {"lookback": "7d"}}
    assert rs.lookback_for(silver, "daily", {"lookback": "1h"}) == timedelta(hours=1)
    assert rs.lookback_for(silver, "daily", {}) == timedelta(days=7)
    assert rs.lookback_for({"layer": {"kind": "silver"}}, "daily") == timedelta(0)
    assert rs.lookback_for({"layer": {"kind": "gold"}}, "daily") == timedelta(days=1)


GOLD = {
    "layer": {"kind": "gold", "slug": "shop-gold"},
    "sources": [{"name": "orders", "version": 2}],
    "marts": [
        {
            "slug": "sales",
            "requirements": {"on_check_failure": "quarantine"},
            "jobs": [
                {
                    "name": "shop-gold-sales-daily",
                    "cadence": "daily",
                    "lookback": "2d",
                    "tables": ["dim_date", "fct_sales", "fct_sales_quarantine"],
                }
            ],
            "tables": [
                {"name": "dim_date", "kind": "dimension", "sources": []},
                {"name": "fct_sales", "kind": "fact", "sources": ["orders"]},
                {
                    "name": "fct_sales_quarantine",
                    "kind": "quarantine",
                    "table": "fct_sales",
                    "sources": ["orders"],
                },
            ],
        }
    ],
}


def test_a_mart_runs_its_jobs_tables_with_its_quarantine_and_check_failure(tmp_path, monkeypatch):
    (tmp_path / "system.yaml").write_text(yaml.safe_dump(GOLD))
    monkeypatch.setenv("HOPS_START_TIME", "2026-12-12T00:00:00Z")
    monkeypatch.setenv("HOPS_END_TIME", "2026-12-13T00:00:00Z")
    layer = rs.Layer(tmp_path, "daily", "sales")
    assert [t["name"] for t in layer.tables] == ["dim_date", "fct_sales"]
    assert layer.rejects["fct_sales"]["name"] == "fct_sales_quarantine"
    assert layer.on_check_failure == "quarantine" and layer.used == ["orders"]
    assert layer.dbt_dir == tmp_path / "marts" / "sales"
    assert layer.read[0] == datetime(2026, 12, 10)
    assert layer.title == "shop-gold-sales-daily"
    with pytest.raises(SystemExit):
        rs.Layer(tmp_path, "daily", "returns")


def test_a_tables_metrics_are_in_its_description():
    table = {
        "description": "One row per sale.",
        "metrics": [
            {"name": "revenue", "formula": "sum(amount)", "unit": "EUR"},
            {"name": "orders", "formula": "count(distinct order_id)"},
        ],
    }
    assert rs.describe(table) == (
        "One row per sale. Metrics: revenue = sum(amount) (EUR); orders = count(distinct order_id)."
    )
    assert rs.describe({"description": "Plain."}) == "Plain."


def test_a_description_never_passes_the_limit_hopsworks_sets():
    metrics = [{"name": f"m{i}", "formula": "sum(x) " * 10} for i in range(9)]
    described = rs.describe({"description": "One row per sale.", "metrics": metrics})
    assert len(described) <= rs.DESCRIPTION_LIMIT
    assert described.startswith("One row per sale. Metrics: m0 = ")
    long = rs.describe({"description": "x" * 400})
    assert len(long) == rs.DESCRIPTION_LIMIT and long.endswith("…")


def test_schema_changes_that_break_the_models_and_that_do_not():
    recorded = {"a": "bigint", "b": "varchar"}
    assert rs.schema_diff(recorded, dict(recorded)) == ([], [])
    assert rs.schema_diff(recorded, {"a": "integer", "c": "varchar"}) == (
        ["column b removed", "column a changed from bigint to integer"],
        ["column c added (varchar)"],
    )


def test_the_rejected_share_is_of_written_and_rejected_rows():
    assert rs.over_limit({"t": (95, 5), "empty": (0, 0)}, 5) == []
    assert rs.over_limit({"t": (94, 6)}, 5) == [
        "t: 6 of 100 rows rejected (6.00% > 5%)"
    ]


class _Cursor:
    """A Trino cursor over rows, as many at a time as it is asked for."""

    def __init__(self, names, rows):
        self.description, self.rows = [(n,) for n in names], rows

    def execute(self, sql):
        self.sql = sql

    def fetchmany(self, size):
        batch, self.rows = self.rows[:size], self.rows[size:]
        return batch


COLUMNS = [
    ("id", "bigint"),
    ("price", "decimal(12,2)"),
    ("at", "timestamp"),
    ("flag", "boolean"),
    ("name", "string"),
]


@pytest.mark.parametrize("batch", [1, 2, 100])
def test_rows_are_typed_whatever_the_batch(monkeypatch, batch):
    monkeypatch.setattr(rs, "BATCH", batch)
    at = datetime(2026, 12, 1, 10, 0, 0, 123456)
    rows = [(1, Decimal("1.50"), at, True, "x"), (None,) * 5, (3, None, at, False, "")]
    got = rs.fetch(_Cursor([n for n, _ in COLUMNS], rows), "select", COLUMNS)
    assert len(got) == 3 and list(got.columns) == [n for n, _ in COLUMNS]
    assert str(got["id"].dtype) == "Int64" and got["id"][0] == 1
    assert "decimal128(12, 2)" in str(got["price"].dtype)
    assert str(got["at"].dtype) == "datetime64[us]" and got["at"][0] == at
    assert got["name"][2] == "" and pd.isna(got["name"][1])


def test_no_rows_keep_their_types():
    got = rs.fetch(_Cursor([n for n, _ in COLUMNS], []), "select", COLUMNS)
    assert len(got) == 0 and str(got["id"].dtype) == "Int64"


def test_dbt_gets_the_window_or_none():
    window = ("2026-12-01 10:00:00", "2026-12-01 11:00:00")
    args = rs.dbt_args("build", Path("p"), Path("t"), window, "tag:hourly")
    given = yaml.safe_load(args[args.index("--vars") + 1])
    assert given == {"start_time": window[0], "end_time": window[1]}
    assert "--vars" not in rs.dbt_args("build", Path("p"), Path("t"), None, "tag:daily")
