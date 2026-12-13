"""client turn IDs, so a message sent twice is handled once

Revision ID: f4a5b6c7d8e9
Revises: e3f4a5b6c7d8
Create Date: 2026-12-13 15:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f4a5b6c7d8e9'
down_revision: Union[str, Sequence[str], None] = 'e3f4a5b6c7d8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Existing turns get no ID (NULL). Unique constraints allow many NULLs, so they don't clash.
    with op.batch_alter_table('turns', schema=None) as batch_op:
        batch_op.add_column(sa.Column('client_turn_id', sa.String(length=64), nullable=True))
        batch_op.create_unique_constraint('uq_turns_session_client_turn', ['session_id', 'client_turn_id'])


def downgrade() -> None:
    with op.batch_alter_table('turns', schema=None) as batch_op:
        batch_op.drop_constraint('uq_turns_session_client_turn', type_='unique')
        batch_op.drop_column('client_turn_id')
