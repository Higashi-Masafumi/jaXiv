"""store untranslated PDF pages

Revision ID: 7ca8c01ee270
Revises: d1de354bc9e5
Create Date: 2026-12-11 03:14:16.967436

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '7ca8c01ee270'
down_revision: Union[str, Sequence[str], None] = 'd1de354bc9e5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
	op.add_column(
		'translated_documents',
		sa.Column(
			'untranslated_pages', sa.ARRAY(sa.Integer()), server_default='{}', nullable=False
		),
	)


def downgrade() -> None:
	op.drop_column('translated_documents', 'untranslated_pages')
