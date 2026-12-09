"""Domain guarantees the DB no longer checks for documents and generation jobs (#113)."""

import uuid
from datetime import UTC, datetime
from enum import Enum
from typing import Any

import pytest

from domain.entities import (
	GenerationJob,
	InvalidGenerationAttemptError,
	InvalidGenerationProgressError,
)
from domain.value_objects import (
	BlogPaperId,
	DocumentSourceType,
	DocumentVisibility,
	GenerationJobStatus,
	GenerationKind,
	InvalidBlogPaperIdError,
	InvalidLanguageCodeError,
	LanguageCode,
	UserId,
)


def _job(**overrides: Any) -> GenerationJob:
	fields: dict[str, Any] = {'kind': GenerationKind.BLOG, **overrides}
	return GenerationJob(
		id=uuid.uuid4(),
		document_id=uuid.uuid4(),
		requested_by=UserId(uuid.uuid4()),
		created_at=datetime.now(UTC),
		**fields,
	)


@pytest.mark.parametrize(
	('enum_class', 'value'),
	[
		(DocumentSourceType, 'web'),
		(DocumentVisibility, 'everyone'),
		(GenerationKind, 'summary'),
		(GenerationJobStatus, 'cancelled'),
	],
)
def test_value_outside_enum_is_rejected(enum_class: type[Enum], value: str) -> None:
	with pytest.raises(ValueError):
		enum_class(value)


@pytest.mark.parametrize(
	'overrides', [{'kind': 'summary'}, {'status': 'cancelled'}], ids=['kind', 'status']
)
def test_job_with_value_outside_enum_is_rejected(overrides: dict[str, str]) -> None:
	with pytest.raises(ValueError):
		_job(**overrides)


@pytest.mark.parametrize(
	'public_id', ['', '2401.123', 'pdf-XYZ', 'pdf-00000000000000000000000000000000x']
)
def test_invalid_public_id_is_rejected(public_id: str) -> None:
	with pytest.raises(InvalidBlogPaperIdError):
		BlogPaperId.from_raw(public_id)


@pytest.mark.parametrize('progress', [-1, 101])
def test_progress_outside_0_to_100_is_rejected(progress: int) -> None:
	with pytest.raises(InvalidGenerationProgressError):
		_job(progress=progress)


def test_negative_attempt_is_rejected() -> None:
	with pytest.raises(InvalidGenerationAttemptError):
		_job(attempt=-1)


@pytest.mark.parametrize('code', ['', '  '])
def test_empty_language_is_rejected(code: str) -> None:
	with pytest.raises(InvalidLanguageCodeError):
		LanguageCode(code)


def test_valid_job_defaults_to_queued_japanese() -> None:
	job = _job(progress=100, attempt=0)
	assert (job.status.value, str(job.language)) == ('queued', 'ja')
