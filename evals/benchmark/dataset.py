"""Load immutable benchmark definitions without giving references to agents."""

import hashlib
from pathlib import Path

from evals.benchmark.schema import BenchmarkDataset, FixtureDataset

DATA_DIR = Path(__file__).parent / "data"


def load_fixtures(path: Path | str | None = None) -> FixtureDataset:
    return load_fixtures_snapshot(path)[0]


def load_dataset(path: Path | str | None = None) -> BenchmarkDataset:
    return load_dataset_snapshot(path)[0]


def load_dataset_snapshot(path: Path | str | None = None) -> tuple[BenchmarkDataset, str]:
    """Hash the exact bytes parsed, avoiding a load/hash race."""
    source = Path(path) if path is not None else DATA_DIR / "scenarios.json"
    raw = source.read_bytes()
    return BenchmarkDataset.model_validate_json(raw), hashlib.sha256(raw).hexdigest()


def load_fixtures_snapshot(path: Path | str | None = None) -> tuple[FixtureDataset, str]:
    source = Path(path) if path is not None else DATA_DIR / "fixtures.json"
    raw = source.read_bytes()
    return FixtureDataset.model_validate_json(raw), hashlib.sha256(raw).hexdigest()


def validate_fixture_links(dataset: BenchmarkDataset, fixtures: FixtureDataset) -> None:
    if dataset.fixtures_version != fixtures.version:
        raise ValueError("Dataset fixtures_version does not match loaded fixtures")
    missing = sorted({scenario.fixture_id for scenario in dataset.scenarios} - fixtures.fixtures.keys())
    if missing:
        raise ValueError(f"Unknown scenario fixtures: {', '.join(missing)}")
