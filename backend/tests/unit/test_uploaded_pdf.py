"""Validation of uploaded PDFs before they are registered (#114)."""

import uuid
from collections.abc import Callable
from pathlib import Path

import pytest

from domain.entities import UploadedPdf
from domain.errors import CorruptedPdfError, EncryptedPdfError, NotAPdfError, PdfTooLargeError
from domain.value_objects import UserId
from infrastructure.pdf import PyMuPdfUploadedPdfValidator
from tests import pdf_samples


@pytest.mark.anyio
@pytest.mark.parametrize(
	'build',
	[pdf_samples.text_pdf, pdf_samples.image_only_pdf, pdf_samples.owner_password_only_pdf],
	ids=['text', 'image-only', 'owner-password-only'],
)
async def test_readable_pdf_is_accepted(tmp_path: Path, build: Callable[[], bytes]) -> None:
	file_path = tmp_path / 'paper.pdf'
	file_path.write_bytes(build())
	await PyMuPdfUploadedPdfValidator().validate(file_path)


@pytest.mark.anyio
@pytest.mark.parametrize(
	('build', 'error'),
	[
		(pdf_samples.fake_pdf, NotAPdfError),
		(pdf_samples.corrupted_pdf, CorruptedPdfError),
		(pdf_samples.password_protected_pdf, EncryptedPdfError),
	],
	ids=['not-pdf', 'corrupted', 'password-protected'],
)
async def test_unusable_file_is_rejected_with_its_reason(
	tmp_path: Path, build: Callable[[], bytes], error: type[Exception]
) -> None:
	file_path = tmp_path / 'paper.pdf'
	file_path.write_bytes(build())
	with pytest.raises(error):
		await PyMuPdfUploadedPdfValidator().validate(file_path)


def test_pdf_up_to_20_mib_is_registered_under_a_private_key() -> None:
	owner_id = UserId(uuid.uuid4())
	uploaded_pdf = UploadedPdf.register(
		owner_id=owner_id, file_name='paper.pdf', byte_size=UploadedPdf.MAX_BYTES
	)
	assert uploaded_pdf.object_key == f'uploads/{owner_id}/{uploaded_pdf.pdf_id}.pdf'
	assert uploaded_pdf.visibility.value == 'private'


def test_pdf_over_20_mib_is_rejected() -> None:
	with pytest.raises(PdfTooLargeError):
		UploadedPdf.register(
			owner_id=UserId(uuid.uuid4()),
			file_name='paper.pdf',
			byte_size=UploadedPdf.MAX_BYTES + 1,
		)
