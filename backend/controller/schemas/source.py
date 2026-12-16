from pydantic import BaseModel, Field


class SourceResponseSchema(BaseModel):
	commit: str | None = Field(
		description='Git commit of the running backend; null when it was built outside Cloud Build'
	)
