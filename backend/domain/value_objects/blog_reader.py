from enum import Enum

from domain.value_objects.user_id import UserId


class AnonymousBlogReader(Enum):
	ANONYMOUS = 'anonymous'


type BlogReader = UserId | AnonymousBlogReader
