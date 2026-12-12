"""mark resumed voice interviews as voice

Before the D54 fix, a voice interview kept channel "text", because the consent step on the
text page creates the session first. Any session with a measured voice reply was a voice
interview, so this corrects the saved rows. No table changes.

Revision ID: c1d2e3f4a5b6
Revises: 847742270f77
Create Date: 2026-12-12 15:40:00

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'c1d2e3f4a5b6'
down_revision: Union[str, Sequence[str], None] = '847742270f77'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "UPDATE interview_sessions SET channel = 'voice' "
        "WHERE id IN (SELECT session_id FROM turns WHERE latency_total_ms IS NOT NULL)"
    )


def downgrade() -> None:
    # Nothing to undo: the old value was simply wrong.
    pass
