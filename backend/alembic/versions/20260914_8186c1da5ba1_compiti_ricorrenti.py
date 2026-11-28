"""compiti ricorrenti

Revision ID: 8186c1da5ba1
Revises: 2240a20a05e1
Create Date: 2026-09-14 21:38:44.493453

Compiti che tornano ogni settimana:
- recurring_tasks: il modello, una riga per giorno della settimana. Gli
  orari sono sa.Time, ore locali ricorrenti come in weekly_slots;
  last_generated_on (sa.Date) e' il giorno dell'ultima generazione, e rende
  idempotente il giro dello scheduler.
- tasks.recurring_task_id: da quale modello viene un compito generato.
  Nullable (i compiti esistenti e quelli creati a mano non ne hanno uno) e
  ON DELETE SET NULL, perche' cancellare il modello non deve toccare i
  compiti gia' generati. La foreign key ha un nome esplicito: in batch mode
  una constraint senza nome non si potrebbe togliere nel downgrade.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8186c1da5ba1'
down_revision: Union[str, Sequence[str], None] = '2240a20a05e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

FK_NAME = 'fk_tasks_recurring_task_id_recurring_tasks'


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('recurring_tasks',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('weekday', sa.Integer(), nullable=False),
    sa.Column('title', sa.String(length=120), nullable=False),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.Column('due_time', sa.Time(), nullable=False),
    sa.Column('remind_time', sa.Time(), nullable=True),
    sa.Column('last_generated_on', sa.Date(), nullable=True),
    sa.Column('created_by_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['created_by_id'], ['people.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('tasks', schema=None) as batch_op:
        batch_op.add_column(sa.Column('recurring_task_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            FK_NAME, 'recurring_tasks', ['recurring_task_id'], ['id'], ondelete='SET NULL'
        )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('tasks', schema=None) as batch_op:
        batch_op.drop_constraint(FK_NAME, type_='foreignkey')
        batch_op.drop_column('recurring_task_id')

    op.drop_table('recurring_tasks')
