from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field

from application.services import GenerationView
from application.usecase import GenerationQueueDrainResult, GenerationQueueDrainStopReason
from domain.repositories import GenerationState
from domain.value_objects import GenerationKind


class LayoutTranslationDownload(BaseModel):
	url: str


class GenerationRequestSchema(BaseModel):
	kind: GenerationKind
	retry_failed: bool = Field(
		default=False,
		description=(
			'Rerun the generation when its latest attempt failed. Without it, a failed '
			'generation is returned as is; it has no effect in any other state.'
		),
	)


class GenerationStatusSchema(BaseModel):
	"""State of one generation kind; ``not_requested`` until the first request."""

	kind: GenerationKind
	status: Literal['not_requested', 'queued', 'running', 'succeeded', 'failed']
	generation_id: uuid.UUID | None = None
	progress: int | None = None
	error_message: str | None = None

	@classmethod
	def from_state(
		cls, kind: GenerationKind, state: GenerationState | None
	) -> GenerationStatusSchema:
		if state is None:
			return cls(kind=kind, status='not_requested')
		return cls(
			kind=kind,
			status=state.job.status.value,
			generation_id=state.job.id,
			progress=state.job.progress,
			error_message=state.job.error_message,
		)

	@classmethod
	def for_each_kind(cls, states: list[GenerationState]) -> list[GenerationStatusSchema]:
		by_kind = {state.job.kind: state for state in states}
		return [cls.from_state(kind, by_kind.get(kind)) for kind in GenerationKind]


class GenerationDetailSchema(GenerationStatusSchema):
	"""State with the result of a succeeded generation: a blog post ID or a translated PDF URL."""

	blog_post_id: uuid.UUID | None = None
	translation_url: str | None = None

	@classmethod
	def from_view(cls, kind: GenerationKind, view: GenerationView | None) -> GenerationDetailSchema:
		if view is None:
			return cls(kind=kind, status='not_requested')
		return cls(
			**GenerationStatusSchema.from_state(kind, view.state).model_dump(),
			blog_post_id=view.state.blog_post_id,
			translation_url=view.translation_url,
		)

	@classmethod
	def for_each_kind_views(cls, views: list[GenerationView]) -> list[GenerationDetailSchema]:
		by_kind = {view.state.job.kind: view for view in views}
		return [cls.from_view(kind, by_kind.get(kind)) for kind in GenerationKind]


class GenerationWorkerRunResponse(BaseModel):
	"""How one worker run ended: the queue ran dry, or its time budget ran out first."""

	processed_messages: int
	stop_reason: GenerationQueueDrainStopReason

	@classmethod
	def from_result(cls, result: GenerationQueueDrainResult) -> GenerationWorkerRunResponse:
		return cls(processed_messages=result.processed_messages, stop_reason=result.stop_reason)
