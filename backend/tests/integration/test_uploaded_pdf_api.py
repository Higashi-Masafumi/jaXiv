"""Registering, listing and opening private uploaded PDFs through the API (#114)."""

import asyncio
import uuid
from collections.abc import Callable

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from domain.entities import UploadedPdf
from infrastructure.dependencies import get_uploaded_pdf_storage_repository
from infrastructure.s3 import S3UploadedPdfStorageRepository
from infrastructure.s3.client import create_s3_client
from infrastructure.s3.config import S3StorageConfig
from tests import pdf_samples

from tests.integration.conftest import CurrentUser

PUBLIC_OBJECT_BASE_URL = 'http://127.0.0.1:54321/storage/v1/object/public'


def _upload(client: TestClient, content: bytes, file_name: str = 'paper.pdf') -> httpx.Response:
	return client.post('/api/v1/pdfs', files={'file': (file_name, content, 'application/pdf')})


async def _count_objects(config: S3StorageConfig, prefix: str) -> int:
	async with create_s3_client(config) as s3:
		listed = await s3.list_objects_v2(Bucket=config.uploaded_pdfs_bucket_name, Prefix=prefix)
	return listed['KeyCount']


# region S1: owner registers, lists and opens


def test_owner_registers_lists_and_opens_pdf(pdf_api: TestClient) -> None:
	content = pdf_samples.text_pdf()

	registered = _upload(pdf_api, content)

	assert registered.status_code == 201
	body = registered.json()
	assert body['pdf_id'].startswith('pdf-')
	assert body['file_name'] == 'paper.pdf'
	assert body['created_at']

	# Reload: list and detail come from the DB, not from the upload response.
	listed = pdf_api.get('/api/v1/pdfs').json()
	assert [item['pdf_id'] for item in listed['items']] == [body['pdf_id']]
	assert listed['total'] == 1

	detail = pdf_api.get(f'/api/v1/pdfs/{body["pdf_id"]}')
	assert detail.status_code == 200
	view_url = httpx.URL(detail.json()['view_url'])
	assert view_url.host == 'localhost'
	opened = httpx.get(view_url)
	assert opened.status_code == 200
	assert opened.content == content


def test_scanned_pdf_without_text_is_registered(pdf_api: TestClient) -> None:
	assert _upload(pdf_api, pdf_samples.image_only_pdf()).status_code == 201


def test_list_is_newest_first_and_paginated(pdf_api: TestClient) -> None:
	pdf_ids = [_upload(pdf_api, pdf_samples.text_pdf()).json()['pdf_id'] for _ in range(3)]

	first = pdf_api.get('/api/v1/pdfs', params={'page': 1, 'page_size': 2}).json()
	second = pdf_api.get('/api/v1/pdfs', params={'page': 2, 'page_size': 2}).json()

	assert [item['pdf_id'] for item in first['items'] + second['items']] == pdf_ids[::-1]
	assert (first['total'], first['total_pages']) == (3, 2)


def test_view_url_expires_in_10_minutes(pdf_api: TestClient) -> None:
	pdf_id = _upload(pdf_api, pdf_samples.text_pdf()).json()['pdf_id']

	view_url = httpx.URL(pdf_api.get(f'/api/v1/pdfs/{pdf_id}').json()['view_url'])

	assert view_url.params['X-Amz-Expires'] == str(int(UploadedPdf.VIEW_URL_TTL.total_seconds()))
	assert UploadedPdf.VIEW_URL_TTL.total_seconds() == 600


def test_pdf_has_no_public_url(pdf_api: TestClient, private_bucket: S3StorageConfig) -> None:
	pdf_id = _upload(pdf_api, pdf_samples.text_pdf()).json()['pdf_id']
	view_url = httpx.URL(pdf_api.get(f'/api/v1/pdfs/{pdf_id}').json()['view_url'])
	object_key = view_url.path.split(f'/{private_bucket.uploaded_pdfs_bucket_name}/', 1)[1]

	public = httpx.get(
		f'{PUBLIC_OBJECT_BASE_URL}/{private_bucket.uploaded_pdfs_bucket_name}/{object_key}'
	)

	assert public.status_code != 200


# endregion

# region S2: other users, bad input and storage failure


@pytest.mark.parametrize(
	'request_api',
	[
		lambda client: client.get('/api/v1/pdfs'),
		lambda client: client.get('/api/v1/pdfs/pdf-00000000000000000000000000000000'),
		lambda client: _upload(client, pdf_samples.text_pdf()),
	],
	ids=['list', 'detail', 'register'],
)
def test_unauthenticated_request_is_401(
	pdf_api: TestClient,
	current_user: CurrentUser,
	request_api: Callable[[TestClient], httpx.Response],
) -> None:
	current_user.user_id = None
	assert request_api(pdf_api).status_code == 401


def test_other_user_cannot_see_or_open_pdf(pdf_api: TestClient, current_user: CurrentUser) -> None:
	pdf_id = _upload(pdf_api, pdf_samples.text_pdf()).json()['pdf_id']

	current_user.user_id = uuid.uuid4()

	assert pdf_api.get(f'/api/v1/pdfs/{pdf_id}').status_code == 404
	assert pdf_api.get('/api/v1/pdfs').json()['items'] == []


def test_unknown_pdf_is_404(pdf_api: TestClient) -> None:
	assert pdf_api.get('/api/v1/pdfs/pdf-00000000000000000000000000000000').status_code == 404


def test_malformed_pdf_id_is_400(pdf_api: TestClient) -> None:
	assert pdf_api.get('/api/v1/pdfs/not-a-pdf-id').status_code == 400


@pytest.mark.parametrize(
	('content', 'status_code', 'reason'),
	[
		(pdf_samples.fake_pdf(), 400, 'not_pdf'),
		(pdf_samples.corrupted_pdf(), 400, 'corrupted'),
		(pdf_samples.password_protected_pdf(), 400, 'encrypted'),
		(b'%PDF-1.7\n' + b'0' * UploadedPdf.MAX_BYTES, 413, 'too_large'),
	],
	ids=['not-pdf', 'corrupted', 'encrypted', 'too-large'],
)
def test_rejected_upload_leaves_nothing_behind(
	pdf_api: TestClient,
	current_user: CurrentUser,
	private_bucket: S3StorageConfig,
	content: bytes,
	status_code: int,
	reason: str,
) -> None:
	response = _upload(pdf_api, content)

	assert response.status_code == status_code
	assert response.json()['detail'] == {'reason': reason}
	assert pdf_api.get('/api/v1/pdfs').json()['total'] == 0
	assert asyncio.run(_count_objects(private_bucket, f'uploads/{current_user.user_id}/')) == 0


def test_storage_failure_does_not_register_pdf(
	pdf_api: TestClient, private_bucket: S3StorageConfig
) -> None:
	missing_bucket = private_bucket.model_copy(
		update={'uploaded_pdfs_bucket_name': 'bucket-that-does-not-exist'}
	)
	app = pdf_api.app
	assert isinstance(app, FastAPI)
	app.dependency_overrides[get_uploaded_pdf_storage_repository] = lambda: (
		S3UploadedPdfStorageRepository(config=missing_bucket)
	)

	response = _upload(pdf_api, pdf_samples.text_pdf())

	assert response.status_code == 500
	assert pdf_api.get('/api/v1/pdfs').json()['total'] == 0


# endregion
