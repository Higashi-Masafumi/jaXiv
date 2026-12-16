from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class BuildConfig(BaseSettings):
	model_config = SettingsConfigDict(env_file='.env', env_file_encoding='utf-8', extra='ignore')

	source_commit: str = Field(
		default='',
		description=(
			'Git commit the running image was built from. Cloud Build bakes it into the image; '
			'a local build leaves it empty.'
		),
	)


@lru_cache
def get_build_config() -> BuildConfig:
	return BuildConfig()
