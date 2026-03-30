"""add password_hash and is_verified to users

Revision ID: 0005
Revises: 0004
Create Date: 2025-01-05 00:00:00
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import text

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def _col_exists(conn, table, col):
    r = conn.execute(text(
        "SELECT 1 FROM information_schema.columns WHERE table_name=:t AND column_name=:c"
    ), {"t": table, "c": col})
    return r.fetchone() is not None


def upgrade() -> None:
    conn = op.get_bind()
    if not _col_exists(conn, 'users', 'password_hash'):
        op.add_column('users', sa.Column('password_hash', sa.String(), nullable=True))
    if not _col_exists(conn, 'users', 'is_verified'):
        op.add_column('users', sa.Column('is_verified', sa.Boolean(), nullable=False, server_default='false'))


def downgrade() -> None:
    conn = op.get_bind()
    if _col_exists(conn, 'users', 'is_verified'):
        op.drop_column('users', 'is_verified')
    if _col_exists(conn, 'users', 'password_hash'):
        op.drop_column('users', 'password_hash')
