"""reliability metrics: cut-offs on candidate turns, judge format attempts on reports (D77)

Revision ID: e9f0a1b2c3d4
Revises: d8e9f0a1b2c3
Create Date: 2026-12-19

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = 'e9f0a1b2c3d4'
down_revision: Union[str, Sequence[str], None] = 'd8e9f0a1b2c3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('turns', schema=None) as batch_op:
        batch_op.add_column(sa.Column('cut_offs', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('cut_offs_heard', sa.Integer(), nullable=True))
    with op.batch_alter_table('reports', schema=None) as batch_op:
        batch_op.add_column(sa.Column('judge_format_attempts', sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('reports', schema=None) as batch_op:
        batch_op.drop_column('judge_format_attempts')
    with op.batch_alter_table('turns', schema=None) as batch_op:
        batch_op.drop_column('cut_offs_heard')
        batch_op.drop_column('cut_offs')
