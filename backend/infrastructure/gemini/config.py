from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import SecretStr, Field
from functools import lru_cache
from typing import Literal


class GeminiConfig(BaseSettings):
	model_config = SettingsConfigDict(env_file='.env', env_file_encoding='utf-8', extra='ignore')
	gemini_api_key: SecretStr = Field(
		default=SecretStr(''), description='The API key for the Gemini API'
	)

	blog_gemini_backend: Literal['developer', 'vertex'] = 'developer'
	blog_gemini_model: str = 'gemini-3-flash-preview'
	chat_gemini_backend: Literal['developer', 'vertex'] | None = None
	chat_gemini_model: str = 'gemini-3.8-flash'
	chat_gemini_thinking_level: Literal['LOW', 'MEDIUM', 'HIGH'] = 'LOW'
	google_cloud_project: str = ''
	google_cloud_location: str = 'global'


@lru_cache
def get_gemini_config() -> GeminiConfig:
	return GeminiConfig()
