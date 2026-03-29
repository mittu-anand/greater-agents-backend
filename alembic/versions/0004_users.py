"""users table for Google OAuth

Revision ID: 0004
Revises: 0003
Create Date: 2025-01-04 00:00:00
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import text

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def _table_exists(conn, table):
    r = conn.execute(text("SELECT 1 FROM information_schema.tables WHERE table_name=:t"), {"t": table})
    return r.fetchone() is not None


def upgrade() -> None:
    conn = op.get_bind()
    if not _table_exists(conn, 'users'):
        op.create_table('users',
            sa.Column('id',         sa.String(),                  primary_key=True),
            sa.Column('email',      sa.String(),                  nullable=False, unique=True),
            sa.Column('name',       sa.String(),                  nullable=False, server_default=''),
            sa.Column('picture',    sa.String(),                  nullable=False, server_default=''),
            sa.Column('google_id',  sa.String(),                  nullable=True,  unique=True),
            sa.Column('created_at', sa.DateTime(timezone=True),   nullable=False),
            sa.Column('last_login', sa.DateTime(timezone=True),   nullable=False),
        )


def downgrade() -> None:
    op.drop_table('users')
