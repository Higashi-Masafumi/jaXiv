from enum import Enum


class GenerationJobStatus(str, Enum):
	QUEUED = 'queued'
	RUNNING = 'running'
	SUCCEEDED = 'succeeded'
	FAILED = 'failed'
