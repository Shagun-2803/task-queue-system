"""add task_type

Adds tasks.task_type, which selects the retry policy. server_default fills
existing rows with 'default', so NOT NULL is safe on a non-empty table.

Revision ID: 2bae202411fd
Revises: 41c14d9e4b19
Create Date: 2026-12-21 12:51:20.677387

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '2bae202411fd'
down_revision: Union[str, None] = '41c14d9e4b19'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('tasks', schema=None) as batch_op:
        batch_op.add_column(sa.Column('task_type', sa.String(length=50), server_default='default', nullable=False))
        batch_op.create_index(batch_op.f('ix_tasks_task_type'), ['task_type'], unique=False)



def downgrade() -> None:
    with op.batch_alter_table('tasks', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_tasks_task_type'))
        batch_op.drop_column('task_type')

