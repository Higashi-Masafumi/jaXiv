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

	layout_translation_model: str = 'gemini-3.5-flash-lite'
	layout_translation_requests_per_minute: int = Field(default=15, gt=0)
	layout_translation_base_url: str = 'https://generativelanguage.googleapis.com/v1beta/openai/'

	worker_visibility_timeout_seconds: int = Field(
		default=300,
		description='How long a delivered message stays hidden before another worker may take it',
	)
	worker_visibility_extension_interval_seconds: int = Field(
		default=60,
		description="How often a running attempt pushes its message's visibility timeout back",
	)
	worker_retry_delay_seconds: int = Field(
		default=30, description='Delay before a transient failure is delivered again'
	)
	worker_run_time_budget_seconds: int = Field(
		default=3540,
		gt=0,
		description=(
			'How long one worker run keeps processing messages. Kept a minute below the '
			'60-minute Cloud Run request timeout so the run ends before the request is cut.'
		),
	)


@lru_cache
def get_generation_config() -> GenerationConfig:
	return GenerationConfig()
