"""programma fisso settimanale e variazioni

Revision ID: 124eeb902acc
Revises: c060d16b36e2
Create Date: 2026-09-13 00:50:53.256608

Due cose decise insieme, per il programma fisso settimanale:
- weekly_slots: impegni ricorrenti ("lunedi' 18-19 nuoto"). Gli orari sono
  sa.Time, non DateTime: ore locali che si ripetono, non istanti (vedi il
  commento su WeeklySlot in app/models.py).
- entries.is_variation: flag manuale "questa voce devia dal programma".
  NOT NULL con default a livello di database, perche' le voci esistenti
  devono ricevere un valore durante la ricostruzione della tabella in
  batch mode; il modello non ha server_default e Alembic non lo confronta.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '124eeb902acc'
down_revision: Union[str, Sequence[str], None] = 'c060d16b36e2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('weekly_slots',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('person_id', sa.Integer(), nullable=False),
    sa.Column('weekday', sa.Integer(), nullable=False),
    sa.Column('label', sa.String(length=120), nullable=False),
    sa.Column('location', sa.String(length=120), nullable=True),
    sa.Column('start_time', sa.Time(), nullable=True),
    sa.Column('end_time', sa.Time(), nullable=True),
    sa.Column('created_by_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['created_by_id'], ['people.id'], ),
    sa.ForeignKeyConstraint(['person_id'], ['people.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('weekly_slots', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_weekly_slots_person_id'), ['person_id'], unique=False)

    with op.batch_alter_table('entries', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column('is_variation', sa.Boolean(), nullable=False, server_default=sa.false())
        )



def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('entries', schema=None) as batch_op:
        batch_op.drop_column('is_variation')

    with op.batch_alter_table('weekly_slots', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_weekly_slots_person_id'))

    op.drop_table('weekly_slots')
