import pytest

from generate_synthetic_pii import generate_dataset


@pytest.fixture(scope="session")
def synthetic(tmp_path_factory):
    """200 fictional documents + ground truth, generated once per test run."""
    out = tmp_path_factory.mktemp("synthetic_session")
    records = generate_dataset(200, 42, out)
    return out, records


@pytest.fixture(scope="session")
def sample_text(synthetic):
    out, records = synthetic
    return (out / "documents" / records[0]["filename"]).read_text(encoding="utf-8")
