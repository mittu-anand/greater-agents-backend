"""deploy columns: farms.agent_service_url, servers.ssh_credential_id

Revision ID: 0003
Revises: 0002
Create Date: 2025-01-03 00:00:00
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import text

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def _col_exists(conn, table, col):
    r = conn.execute(text(
        "SELECT 1 FROM information_schema.columns "
        "WHERE table_name=:t AND column_name=:c"
    ), {"t": table, "c": col})
    return r.fetchone() is not None


def upgrade() -> None:
    conn = op.get_bind()

    # farms.agent_service_url
    if not _col_exists(conn, 'farms', 'agent_service_url'):
        op.add_column('farms', sa.Column(
            'agent_service_url', sa.String(),
            nullable=False, server_default='http://localhost:8001'
        ))

    # servers.ssh_credential_id  (nullable FK to credentials)
    if not _col_exists(conn, 'servers', 'ssh_credential_id'):
        op.add_column('servers', sa.Column(
            'ssh_credential_id', sa.String(), nullable=True
        ))
        # Add FK constraint (best-effort — skip if credentials table doesn't exist yet)
        try:
            op.create_foreign_key(
                'servers_ssh_credential_id_fkey',
                'servers', 'credentials',
                ['ssh_credential_id'], ['id'],
                ondelete='SET NULL',
            )
        except Exception:
            pass


def downgrade() -> None:
    conn = op.get_bind()
    try:
        op.drop_constraint('servers_ssh_credential_id_fkey', 'servers', type_='foreignkey')
    except Exception:
        pass
    if _col_exists(conn, 'servers', 'ssh_credential_id'):
        op.drop_column('servers', 'ssh_credential_id')
    if _col_exists(conn, 'farms', 'agent_service_url'):
        op.drop_column('farms', 'agent_service_url')
