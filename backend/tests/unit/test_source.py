from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from controller.source import router
from infrastructure.build_info import get_build_config
from infrastructure.dependencies import get_source_commit


def _client() -> TestClient:
	app = FastAPI()
	app.include_router(router)
	return TestClient(app)


@pytest.fixture(autouse=True)
def fresh_build_config() -> None:
	get_build_config.cache_clear()


def test_source_returns_the_commit_the_image_was_built_from(
	monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setenv('SOURCE_COMMIT', '0123456789abcdef0123456789abcdef01234567')

	response = _client().get('/api/v1/source')

	assert response.status_code == 200
	assert response.json() == {'commit': '0123456789abcdef0123456789abcdef01234567'}


@pytest.mark.parametrize('value', [None, ''])
def test_source_reports_an_unknown_commit_outside_a_build(
	monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
	# A local image built without the build argument gets an empty SOURCE_COMMIT.
	if value is None:
		monkeypatch.delenv('SOURCE_COMMIT', raising=False)
	else:
		monkeypatch.setenv('SOURCE_COMMIT', value)

	assert get_source_commit() is None
	assert _client().get('/api/v1/source').json() == {'commit': None}
