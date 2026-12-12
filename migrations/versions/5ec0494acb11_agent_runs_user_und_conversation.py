"""agent_runs user und conversation

Revision ID: 5ec0494acb11
Revises: 035ced963d71
Create Date: 2026-12-02 15:38:08.958519

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '5ec0494acb11'
down_revision = '035ced963d71'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('agent_runs', sa.Column('user_id', sa.Integer(), nullable=True))
    op.add_column('agent_runs', sa.Column('conversation_id', sa.Integer(), nullable=True))
    op.create_index(op.f('ix_agent_runs_conversation_id'), 'agent_runs', ['conversation_id'], unique=False)
    op.create_index(op.f('ix_agent_runs_user_id'), 'agent_runs', ['user_id'], unique=False)
    op.create_foreign_key('agent_runs_conversation_id_fkey', 'agent_runs', 'conversations', ['conversation_id'], ['id'])
    op.create_foreign_key('agent_runs_user_id_fkey', 'agent_runs', 'users', ['user_id'], ['id'])
    # ### end Alembic commands ###


def downgrade():
    op.drop_constraint('agent_runs_user_id_fkey', 'agent_runs', type_='foreignkey')
    op.drop_constraint('agent_runs_conversation_id_fkey', 'agent_runs', type_='foreignkey')
    op.drop_index(op.f('ix_agent_runs_user_id'), table_name='agent_runs')
    op.drop_index(op.f('ix_agent_runs_conversation_id'), table_name='agent_runs')
    op.drop_column('agent_runs', 'conversation_id')
    op.drop_column('agent_runs', 'user_id')
    # ### end Alembic commands ###
