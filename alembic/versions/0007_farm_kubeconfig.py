"""farm kubeconfig field

Revision ID: 0007
Revises: 0006
Create Date: 2025-01-07 00:00:00
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import text

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def _col_exists(conn, table, col):
    r = conn.execute(text(
        "SELECT 1 FROM information_schema.columns WHERE table_name=:t AND column_name=:c"
    ), {"t": table, "c": col})
    return r.fetchone() is not None


def upgrade() -> None:
    conn = op.get_bind()
    if not _col_exists(conn, 'farms', 'kubeconfig'):
        op.add_column('farms', sa.Column('kubeconfig', sa.Text(), nullable=False, server_default=''))


def downgrade() -> None:
    conn = op.get_bind()
    if _col_exists(conn, 'farms', 'kubeconfig'):
        op.drop_column('farms', 'kubeconfig')
