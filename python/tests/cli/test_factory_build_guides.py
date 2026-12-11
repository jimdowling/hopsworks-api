"""What the build command and the factories' guides say about slow work, waiting and measuring."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

from hopsworks.cli import scaffold


CLI = Path(scaffold.__file__).resolve().parent
REFERENCES = CLI.parent / "skills" / "ml" / "hops-reqs" / "references"
RECOMMENDER = REFERENCES / "recommender"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_the_build_command_waits_on_exits():
    build = (CLI / "templates" / "hops-build.md").read_text()
    assert "**Start slow work first and go on.**" in build
    assert "**Wait on an exit, never on a process search.**" in build
    # Two logins in one certificate folder can read half-written files.
    assert "HOPSWORKS_CERT_FOLDER=$(mktemp -d)" in build


def test_the_recommender_benchmark_asks_for_customers_that_exist():
    module = _load(RECOMMENDER / "benchmark_requests.py", "recs_benchmark_requests")
    ids = [f"c{i}" for i in range(30)]
    group = SimpleNamespace(
        select=lambda columns: SimpleNamespace(read=lambda: {"customer_id": ids})
    )
    store = SimpleNamespace(get_feature_group=lambda name, version: group)
    project = SimpleNamespace(get_feature_store=lambda: store)
    requests = module.requests(project, 10)
    assert len(requests) == 10
    assert all(r[0]["customer_id"] in ids and r[0]["k"] == 12 for r in requests)
    assert requests == module.requests(project, 10)


def test_the_recommender_is_resized_before_it_is_measured():
    guide = (REFERENCES / "recommender.md").read_text()
    infer = guide[guide.index("## infer") : guide.index("## app")]
    assert infer.index("scaling.min_instances = 2") < infer.index("bench-1")
    order = guide[guide.index("## Build order") : guide.index("## data")]
    assert "before `reqs`" in order
    recipe = guide[guide.index("## The environments") : guide.index("## The jobs")]
    # A search for the process finds the shell that runs the search.
    assert "pgrep" not in recipe
    assert recipe.index("-jobs-env --from") < recipe.index("-inference-env --from")
    assert recipe.index("env-jobs.exit") < recipe.index("hops job deploy")
    assert recipe.count("HOPSWORKS_CERT_FOLDER=$(mktemp -d)") == 1
