"""store candidate link tokens only as SHA-256 hashes

Existing links keep working: each stored token is replaced by its hash, and the API now
looks candidates up by the hash of the token in the link. See DECISIONS D59.

Revision ID: e3f4a5b6c7d8
Revises: d2e3f4a5b6c7
Create Date: 2026-12-13 12:00:00

"""
import hashlib
import secrets
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e3f4a5b6c7d8'
down_revision: Union[str, Sequence[str], None] = 'd2e3f4a5b6c7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _sha256(token: str) -> str:
    # The same as sahayak.security.hash_link_token, copied on purpose: a migration must keep
    # doing exactly what it did when it was written, even if the app code changes later.
    return hashlib.sha256(token.encode()).hexdigest()


def upgrade() -> None:
    with op.batch_alter_table('candidates', schema=None) as batch_op:
        batch_op.add_column(sa.Column('link_token_hash', sa.String(length=64), nullable=True))
    connection = op.get_bind()
    for candidate_id, token in connection.execute(sa.text("SELECT id, link_token FROM candidates")).fetchall():
        connection.execute(
            sa.text("UPDATE candidates SET link_token_hash = :hash WHERE id = :id"),
            {"hash": _sha256(token), "id": candidate_id},
        )
    with op.batch_alter_table('candidates', schema=None) as batch_op:
        batch_op.alter_column('link_token_hash', existing_type=sa.String(length=64), nullable=False)
        batch_op.create_index(batch_op.f('ix_candidates_link_token_hash'), ['link_token_hash'], unique=True)
        batch_op.drop_index(batch_op.f('ix_candidates_link_token'))
        batch_op.drop_column('link_token')


def downgrade() -> None:
    # A hash can't be turned back into the token, so old links can't be restored:
    # every candidate gets a new random token (links sent before the downgrade stop working).
    with op.batch_alter_table('candidates', schema=None) as batch_op:
        batch_op.add_column(sa.Column('link_token', sa.String(length=100), nullable=True))
    connection = op.get_bind()
    for (candidate_id,) in connection.execute(sa.text("SELECT id FROM candidates")).fetchall():
        connection.execute(
            sa.text("UPDATE candidates SET link_token = :token WHERE id = :id"),
            {"token": secrets.token_urlsafe(32), "id": candidate_id},
        )
    with op.batch_alter_table('candidates', schema=None) as batch_op:
        batch_op.alter_column('link_token', existing_type=sa.String(length=100), nullable=False)
        batch_op.create_index(batch_op.f('ix_candidates_link_token'), ['link_token'], unique=True)
        batch_op.drop_index(batch_op.f('ix_candidates_link_token_hash'))
        batch_op.drop_column('link_token_hash')
