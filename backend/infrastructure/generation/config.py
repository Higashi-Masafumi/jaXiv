from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from domain.value_objects import GenerationKind


class GenerationConfig(BaseSettings):
	model_config = SettingsConfigDict(env_file='.env', env_file_encoding='utf-8', extra='ignore')

	generation_enabled_kinds: list[GenerationKind] = Field(
		default_factory=list,
		description=(
			'Generation kinds a worker handles, as a JSON array (e.g. ["blog"]). '
			'Requests for other kinds are refused until their worker is enabled.'
		),
	)


@lru_cache
def get_generation_config() -> GenerationConfig:
	return GenerationConfig()
