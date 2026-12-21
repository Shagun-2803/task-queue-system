"""add dispatched_at

Set by the dispatcher when it hands a task to Celery; NULL means not sent yet.
Existing rows stay NULL: on upgrade, already-pending tasks will be picked up
by the dispatcher. That is right for tasks never sent, but a task that the
old code already sent to Celery would be sent again (the worker's
compare-and-set PENDING -> PROCESSING lets only one copy run).

Revision ID: 2bf799b2cb78
Revises: 2bae202411fd
Create Date: 2026-12-21 13:04:26.947365

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '2bf799b2cb78'
down_revision: Union[str, None] = '2bae202411fd'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('tasks', schema=None) as batch_op:
        batch_op.add_column(sa.Column('dispatched_at', sa.DateTime(timezone=True), nullable=True))



def downgrade() -> None:
    with op.batch_alter_table('tasks', schema=None) as batch_op:
        batch_op.drop_column('dispatched_at')

