import pytest


@pytest.fixture
def anyio_backend() -> str:
	# The app runs on asyncio only.
	return 'asyncio'
