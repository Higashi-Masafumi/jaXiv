from datetime import timedelta
from pathlib import Path

from domain.repositories import IUploadedPdfStorageRepository
from infrastructure.s3.client import create_s3_client
from infrastructure.s3.config import S3StorageConfig


class S3UploadedPdfStorageRepository(IUploadedPdfStorageRepository):
	"""Uploaded PDFs in a private S3-compatible bucket, opened only through presigned URLs."""

	def __init__(self, config: S3StorageConfig):
		self._config = config
		self._bucket_name = config.uploaded_pdfs_bucket_name
		# Presigning is computed locally, so only the URL's host changes; the signature
		# covers that host, which is why it cannot be rewritten afterwards.
		self._presign_config = config.model_copy(
			update={'s3_endpoint_url': config.s3_presign_endpoint_url or config.s3_endpoint_url}
		)

	async def save(self, object_key: str, file_path: Path) -> None:
		async with create_s3_client(self._config) as s3:
			with file_path.open('rb') as body:
				await s3.put_object(
					Bucket=self._bucket_name,
					Key=object_key,
					Body=body,
					ContentType='image/png'
					if file_path.suffix.lower() == '.png'
					else 'application/pdf',
				)

	async def download(self, object_key: str, file_path: Path) -> None:
		async with create_s3_client(self._config) as s3:
			await s3.download_file(self._bucket_name, object_key, str(file_path))

	async def create_signed_url(
		self, object_key: str, expires_in: timedelta, *, attachment: bool = False
	) -> str:
		params = {'Bucket': self._bucket_name, 'Key': object_key}
		if attachment:
			params['ResponseContentDisposition'] = 'attachment; filename="translated.pdf"'
		async with create_s3_client(self._presign_config) as s3:
			return await s3.generate_presigned_url(
				'get_object',
				Params=params,
				ExpiresIn=int(expires_in.total_seconds()),
			)
