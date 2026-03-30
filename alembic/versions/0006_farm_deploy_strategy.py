"""farm deploy strategy fields

Revision ID: 0006
Revises: 0005
Create Date: 2025-01-06 00:00:00
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import text

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def _col_exists(conn, table, col):
    r = conn.execute(text(
        "SELECT 1 FROM information_schema.columns WHERE table_name=:t AND column_name=:c"
    ), {"t": table, "c": col})
    return r.fetchone() is not None


def upgrade() -> None:
    conn = op.get_bind()
    if not _col_exists(conn, 'farms', 'deploy_strategy'):
        op.add_column('farms', sa.Column('deploy_strategy', sa.String(), nullable=False, server_default='build'))
    if not _col_exists(conn, 'farms', 'docker_image'):
        op.add_column('farms', sa.Column('docker_image', sa.String(), nullable=False, server_default=''))
    if not _col_exists(conn, 'farms', 'registry_user'):
        op.add_column('farms', sa.Column('registry_user', sa.String(), nullable=False, server_default=''))
    if not _col_exists(conn, 'farms', 'registry_token'):
        op.add_column('farms', sa.Column('registry_token', sa.Text(), nullable=False, server_default=''))


def downgrade() -> None:
    conn = op.get_bind()
    for col in ['registry_token', 'registry_user', 'docker_image', 'deploy_strategy']:
        if _col_exists(conn, 'farms', col):
            op.drop_column('farms', col)
