"""initial schema

Revision ID: 0001
Revises:
Create Date: 2025-01-01 00:00:00
"""
from alembic import op
import sqlalchemy as sa

revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('farms',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('description', sa.Text(), nullable=False, server_default=''),
        sa.Column('target_type', sa.String(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table('agents',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('farm_id', sa.String(), sa.ForeignKey('farms.id', ondelete='CASCADE'), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('description', sa.Text(), nullable=False, server_default=''),
        sa.Column('status', sa.String(), nullable=False, server_default='pending'),
        sa.Column('toolkit', sa.String(), nullable=False),
        sa.Column('model_id', sa.String(), nullable=False, server_default=''),
        sa.Column('model_name', sa.String(), nullable=False, server_default=''),
        sa.Column('provider', sa.String(), nullable=False, server_default=''),
        sa.Column('server_host', sa.String(), nullable=False, server_default=''),
        sa.Column('container_id', sa.String(), nullable=False, server_default=''),
        sa.Column('deployed_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('uptime_seconds', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('last_run', sa.DateTime(timezone=True), nullable=False),
        sa.Column('tool_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('purpose_tag', sa.String(), nullable=False, server_default=''),
        sa.Column('system_prompt', sa.Text(), nullable=False, server_default=''),
        sa.Column('trigger_type', sa.String(), nullable=False, server_default='manual'),
        sa.Column('trigger_config', sa.JSON(), nullable=False, server_default='{}'),
        sa.Column('temperature', sa.Float(), nullable=False, server_default='0.7'),
        sa.Column('image', sa.String(), nullable=False, server_default=''),
    )
    op.create_table('agent_tools',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('agent_id', sa.String(), sa.ForeignKey('agents.id', ondelete='CASCADE'), nullable=False),
        sa.Column('tool_type', sa.String(), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('display_name', sa.String(), nullable=False, server_default=''),
        sa.Column('config', sa.JSON(), nullable=False, server_default='{}'),
    )
    op.create_table('servers',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('farm_id', sa.String(), sa.ForeignKey('farms.id', ondelete='CASCADE'), nullable=False),
        sa.Column('host', sa.String(), nullable=False),
        sa.Column('port', sa.Integer(), nullable=False, server_default='22'),
        sa.Column('ssh_user', sa.String(), nullable=False, server_default='ubuntu'),
        sa.Column('conn_type', sa.String(), nullable=False, server_default='ssh'),
        sa.Column('container_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('labels', sa.JSON(), nullable=False, server_default='{}'),
        sa.Column('last_tested_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('maintenance', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('status', sa.String(), nullable=False, server_default='unknown'),
    )
    op.create_table('credentials',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('farm_id', sa.String(), sa.ForeignKey('farms.id', ondelete='CASCADE'), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('provider', sa.String(), nullable=False, server_default=''),
        sa.Column('cred_type', sa.String(), nullable=False, server_default='static'),
        sa.Column('secret', sa.Text(), nullable=False, server_default=''),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table('llms',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('farm_id', sa.String(), sa.ForeignKey('farms.id', ondelete='CASCADE'), nullable=False),
        sa.Column('provider', sa.String(), nullable=False),
        sa.Column('model_name', sa.String(), nullable=False),
        sa.Column('display_name', sa.String(), nullable=False, server_default=''),
        sa.Column('api_key', sa.Text(), nullable=False, server_default=''),
        sa.Column('nim_base_url', sa.String(), nullable=False, server_default=''),
        sa.Column('is_default', sa.Boolean(), nullable=False, server_default='false'),
    )
    op.create_table('tools',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('name', sa.String(), unique=True, nullable=False),
        sa.Column('display_name', sa.String(), nullable=False),
        sa.Column('tool_type', sa.String(), nullable=False),
        sa.Column('description', sa.Text(), nullable=False, server_default=''),
        sa.Column('categories', sa.JSON(), nullable=False, server_default='[]'),
        sa.Column('config_schema', sa.JSON(), nullable=False, server_default='{}'),
    )
    op.create_table('agent_runs',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('agent_id', sa.String(), sa.ForeignKey('agents.id', ondelete='CASCADE'), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('ended_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('trigger_type', sa.String(), nullable=False, server_default='manual'),
        sa.Column('status', sa.String(), nullable=False, server_default='running'),
        sa.Column('output', sa.JSON(), nullable=False, server_default='{}'),
    )
    op.create_table('agent_logs',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('agent_id', sa.String(), sa.ForeignKey('agents.id', ondelete='CASCADE'), nullable=False),
        sa.Column('ts', sa.DateTime(timezone=True), nullable=False),
        sa.Column('level', sa.String(), nullable=False, server_default='info'),
        sa.Column('message', sa.Text(), nullable=False, server_default=''),
    )


def downgrade() -> None:
    op.drop_table('agent_logs')
    op.drop_table('agent_runs')
    op.drop_table('tools')
    op.drop_table('llms')
    op.drop_table('credentials')
    op.drop_table('servers')
    op.drop_table('agent_tools')
    op.drop_table('agents')
    op.drop_table('farms')
