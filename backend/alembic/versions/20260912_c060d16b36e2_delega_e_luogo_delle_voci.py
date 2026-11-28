"""delega e luogo delle voci

Revision ID: c060d16b36e2
Revises: c3a8e320e00e
Create Date: 2026-09-12 23:32:11.768649

Due colonne nullable in una sola migrazione, perche' decise insieme e
indipendenti tra loro:
- people.managed_by_id: chi puo' creare voci per conto della persona
  (mamma -> persone gestite). Le righe esistenti restano a NULL = nessuna delega.
- entries.location: luogo separato dall'attivita'. Le voci esistenti restano
  a NULL: il luogo che era gia' scritto dentro `label` non viene spostato.

La foreign key ha un nome esplicito: in SQLite il batch mode ricrea la
tabella e nel downgrade serve un nome per poterla togliere.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c060d16b36e2'
down_revision: Union[str, Sequence[str], None] = 'c3a8e320e00e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

FK_MANAGED_BY = 'fk_people_managed_by_id_people'


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table('entries', schema=None) as batch_op:
        batch_op.add_column(sa.Column('location', sa.String(length=120), nullable=True))

    with op.batch_alter_table('people', schema=None) as batch_op:
        batch_op.add_column(sa.Column('managed_by_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key(FK_MANAGED_BY, 'people', ['managed_by_id'], ['id'])


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('people', schema=None) as batch_op:
        batch_op.drop_constraint(FK_MANAGED_BY, type_='foreignkey')
        batch_op.drop_column('managed_by_id')

    with op.batch_alter_table('entries', schema=None) as batch_op:
        batch_op.drop_column('location')
