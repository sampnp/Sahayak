"""interview setup snapshots and prompt / judge versions

Revision ID: a5b6c7d8e9f0
Revises: f4a5b6c7d8e9
Create Date: 2026-12-13 18:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a5b6c7d8e9f0'
down_revision: Union[str, Sequence[str], None] = 'f4a5b6c7d8e9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # All empty for existing rows: we can't know afterwards which prompts or setup they used.
    with op.batch_alter_table('interview_sessions', schema=None) as batch_op:
        batch_op.add_column(sa.Column('config_snapshot', sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column('prompt_version', sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column('model', sa.String(length=100), nullable=True))
    with op.batch_alter_table('reports', schema=None) as batch_op:
        batch_op.add_column(sa.Column('judge_version', sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column('model', sa.String(length=100), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('reports', schema=None) as batch_op:
        batch_op.drop_column('model')
        batch_op.drop_column('judge_version')
    with op.batch_alter_table('interview_sessions', schema=None) as batch_op:
        batch_op.drop_column('model')
        batch_op.drop_column('prompt_version')
        batch_op.drop_column('config_snapshot')
