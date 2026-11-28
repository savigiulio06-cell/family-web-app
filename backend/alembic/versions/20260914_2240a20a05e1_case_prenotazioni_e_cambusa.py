"""case, prenotazioni e cambusa

Revision ID: 2240a20a05e1
Revises: 124eeb902acc
Create Date: 2026-09-14 13:34:19.930405

Gestione case (Fase 7, docs/case.md), tutto in una migrazione perche'
deciso insieme:
- houses: le tre case vacanza, inserite dal seed come le persone;
- bookings + booking_participants: chi va in quale casa e in che giorni
  (sa.Date, non DateTime: si ragiona a giorni interi, end_date incluso), con
  la tabella ponte per i partecipanti, cancellati insieme alla prenotazione;
- house_products: la cambusa, una checklist per casa;
- people.is_house_owner: chi puo' mettere la priorita' a una prenotazione.
  NOT NULL con default a livello di database, come entries.is_variation:
  le righe esistenti devono ricevere un valore durante la ricostruzione in
  batch mode; il modello non ha server_default e Alembic non lo confronta.
  Il seed poi lo mette a vero per Nonno e Nonna.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '2240a20a05e1'
down_revision: Union[str, Sequence[str], None] = '124eeb902acc'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('houses',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('slug', sa.String(length=40), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('name'),
    sa.UniqueConstraint('slug')
    )
    op.create_table('bookings',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('house_id', sa.Integer(), nullable=False),
    sa.Column('start_date', sa.Date(), nullable=False),
    sa.Column('end_date', sa.Date(), nullable=False),
    sa.Column('note', sa.String(length=200), nullable=True),
    sa.Column('is_priority', sa.Boolean(), nullable=False),
    sa.Column('created_by_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['created_by_id'], ['people.id'], ),
    sa.ForeignKeyConstraint(['house_id'], ['houses.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('bookings', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_bookings_house_id'), ['house_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_bookings_start_date'), ['start_date'], unique=False)

    op.create_table('house_products',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('house_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('is_checked', sa.Boolean(), nullable=False),
    sa.Column('updated_by_id', sa.Integer(), nullable=True),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['house_id'], ['houses.id'], ),
    sa.ForeignKeyConstraint(['updated_by_id'], ['people.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('house_products', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_house_products_house_id'), ['house_id'], unique=False)

    op.create_table('booking_participants',
    sa.Column('booking_id', sa.Integer(), nullable=False),
    sa.Column('person_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['booking_id'], ['bookings.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['person_id'], ['people.id'], ),
    sa.PrimaryKeyConstraint('booking_id', 'person_id')
    )
    with op.batch_alter_table('people', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column('is_house_owner', sa.Boolean(), nullable=False, server_default=sa.false())
        )



def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('people', schema=None) as batch_op:
        batch_op.drop_column('is_house_owner')

    op.drop_table('booking_participants')
    with op.batch_alter_table('house_products', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_house_products_house_id'))

    op.drop_table('house_products')
    with op.batch_alter_table('bookings', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_bookings_start_date'))
        batch_op.drop_index(batch_op.f('ix_bookings_house_id'))

    op.drop_table('bookings')
    op.drop_table('houses')
