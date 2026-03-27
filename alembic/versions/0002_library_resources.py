"""library resources

Revision ID: 0002
Revises: 0001
Create Date: 2025-01-02 00:00:00
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import text

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def _col_exists(conn, table, col):
    r = conn.execute(text(
        "SELECT 1 FROM information_schema.columns "
        "WHERE table_name=:t AND column_name=:c"
    ), {"t": table, "c": col})
    return r.fetchone() is not None


def _table_exists(conn, table):
    r = conn.execute(text(
        "SELECT 1 FROM information_schema.tables WHERE table_name=:t"
    ), {"t": table})
    return r.fetchone() is not None


def _fk_exists(conn, table, constraint):
    r = conn.execute(text(
        "SELECT 1 FROM information_schema.table_constraints "
        "WHERE table_name=:t AND constraint_name=:c"
    ), {"t": table, "c": constraint})
    return r.fetchone() is not None


def upgrade() -> None:
    conn = op.get_bind()

    # agents: make farm_id nullable
    if _col_exists(conn, 'agents', 'farm_id'):
        op.alter_column('agents', 'farm_id', nullable=True)

    # agents: add assigned_at
    if not _col_exists(conn, 'agents', 'assigned_at'):
        op.add_column('agents', sa.Column('assigned_at', sa.DateTime(timezone=True), nullable=True))

    # llms: drop farm_id FK and column
    if _fk_exists(conn, 'llms', 'llms_farm_id_fkey'):
        op.drop_constraint('llms_farm_id_fkey', 'llms', type_='foreignkey')
    if _col_exists(conn, 'llms', 'farm_id'):
        op.drop_column('llms', 'farm_id')

    # llms: add is_global, created_by
    if not _col_exists(conn, 'llms', 'is_global'):
        op.add_column('llms', sa.Column('is_global', sa.Boolean(), nullable=False, server_default='true'))
    if not _col_exists(conn, 'llms', 'created_by'):
        op.add_column('llms', sa.Column('created_by', sa.String(), nullable=True))

    # agent_tools: add source_type, source_id
    if not _col_exists(conn, 'agent_tools', 'source_type'):
        op.add_column('agent_tools', sa.Column('source_type', sa.String(), nullable=True))
    if not _col_exists(conn, 'agent_tools', 'source_id'):
        op.add_column('agent_tools', sa.Column('source_id', sa.String(), nullable=True))

    # mcp_servers
    if not _table_exists(conn, 'mcp_servers'):
        op.create_table('mcp_servers',
            sa.Column('id', sa.String(), primary_key=True),
            sa.Column('name', sa.String(), unique=True, nullable=False),
            sa.Column('display_name', sa.String(), nullable=False),
            sa.Column('url', sa.String(), nullable=False),
            sa.Column('auth_type', sa.String(), nullable=False, server_default='none'),
            sa.Column('auth_header_ref', sa.String(), nullable=True),
            sa.Column('nango_connection_id', sa.String(), nullable=True),
            sa.Column('description', sa.Text(), nullable=False, server_default=''),
            sa.Column('categories', sa.JSON(), nullable=False, server_default='[]'),
            sa.Column('health_status', sa.String(), nullable=False, server_default='unknown'),
            sa.Column('last_checked_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        )

    # openapi_specs
    if not _table_exists(conn, 'openapi_specs'):
        op.create_table('openapi_specs',
            sa.Column('id', sa.String(), primary_key=True),
            sa.Column('name', sa.String(), unique=True, nullable=False),
            sa.Column('display_name', sa.String(), nullable=False),
            sa.Column('spec_url', sa.String(), nullable=False),
            sa.Column('spec_content', sa.JSON(), nullable=True),
            sa.Column('auth_type', sa.String(), nullable=False, server_default='none'),
            sa.Column('auth_header_ref', sa.String(), nullable=True),
            sa.Column('description', sa.Text(), nullable=False, server_default=''),
            sa.Column('categories', sa.JSON(), nullable=False, server_default='[]'),
            sa.Column('last_synced_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        )

    # agent_skills
    if not _table_exists(conn, 'agent_skills'):
        op.create_table('agent_skills',
            sa.Column('id', sa.String(), primary_key=True),
            sa.Column('name', sa.String(), unique=True, nullable=False),
            sa.Column('display_name', sa.String(), nullable=False),
            sa.Column('description', sa.Text(), nullable=False, server_default=''),
            sa.Column('system_prompt_fragment', sa.Text(), nullable=False),
            sa.Column('tools', sa.JSON(), nullable=False, server_default='[]'),
            sa.Column('default_config', sa.JSON(), nullable=False, server_default='{}'),
            sa.Column('categories', sa.JSON(), nullable=False, server_default='[]'),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        )

    # agent_skill_assignments
    if not _table_exists(conn, 'agent_skill_assignments'):
        op.create_table('agent_skill_assignments',
            sa.Column('id', sa.String(), primary_key=True),
            sa.Column('agent_id', sa.String(), sa.ForeignKey('agents.id', ondelete='CASCADE'), nullable=False),
            sa.Column('skill_id', sa.String(), sa.ForeignKey('agent_skills.id', ondelete='CASCADE'), nullable=False),
            sa.Column('config_override', sa.JSON(), nullable=False, server_default='{}'),
            sa.Column('applied_at', sa.DateTime(timezone=True), nullable=False),
        )

    # farm_llm_assignments
    if not _table_exists(conn, 'farm_llm_assignments'):
        op.create_table('farm_llm_assignments',
            sa.Column('farm_id', sa.String(), sa.ForeignKey('farms.id', ondelete='CASCADE'), primary_key=True),
            sa.Column('llm_id', sa.String(), sa.ForeignKey('llms.id', ondelete='CASCADE'), primary_key=True),
            sa.Column('is_default', sa.Boolean(), nullable=False, server_default='false'),
        )


def downgrade() -> None:
    conn = op.get_bind()
    for t in ['farm_llm_assignments', 'agent_skill_assignments', 'agent_skills', 'openapi_specs', 'mcp_servers']:
        if _table_exists(conn, t):
            op.drop_table(t)
    for col in ['source_id', 'source_type']:
        if _col_exists(conn, 'agent_tools', col):
            op.drop_column('agent_tools', col)
    for col in ['created_by', 'is_global']:
        if _col_exists(conn, 'llms', col):
            op.drop_column('llms', col)
    if _col_exists(conn, 'agents', 'assigned_at'):
        op.drop_column('agents', 'assigned_at')
