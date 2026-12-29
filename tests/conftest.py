import pytest
from backend.db import isolated_schema
from backend.seed import seed
from backend.agents import offline_extraction
from langsmith import tracing_context


@pytest.fixture(autouse=True)
def offline_models():
    with offline_extraction(), tracing_context(enabled=False):
        yield


@pytest.fixture
def seeded():
    with isolated_schema():
        seed()
        yield
