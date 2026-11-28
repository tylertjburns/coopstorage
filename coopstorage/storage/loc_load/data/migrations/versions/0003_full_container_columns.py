"""Store complete containers: uom as JSON, plus qualifiers and details.

uom_name alone lost the UoM's id and dimensions. location_id (and its index) is dropped:
a container's placement lives in its location's slots, and a second copy here would
drift. Nothing has written to containers before this revision; downgrade refuses to run
on a non-empty table rather than drop the new columns' data.

Revision ID: 0003_full_container_columns
Revises: 0002_layout_scoped_containers
Create Date: 2026-11-28
"""
from alembic import op
import sqlalchemy as sa

revision = '0003_full_container_columns'
down_revision = '0002_layout_scoped_containers'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index('ix_containers_placement', table_name='containers')
    with op.batch_alter_table('containers') as batch:
        batch.drop_column('uom_name')
        batch.drop_column('location_id')
        batch.add_column(sa.Column('uom', sa.JSON, nullable=False))
        batch.add_column(sa.Column('resource_qualifier', sa.JSON))
        batch.add_column(sa.Column('uom_qualifier', sa.JSON))
        batch.add_column(sa.Column('details', sa.JSON))


def downgrade() -> None:
    count = op.get_bind().execute(sa.text('SELECT COUNT(*) FROM containers')).scalar()
    if count:
        raise RuntimeError(f'containers has {count} rows; downgrading would drop their uom, qualifiers and details')
    with op.batch_alter_table('containers') as batch:
        batch.drop_column('details')
        batch.drop_column('uom_qualifier')
        batch.drop_column('resource_qualifier')
        batch.drop_column('uom')
        batch.add_column(sa.Column('uom_name', sa.String(100)))
        batch.add_column(sa.Column('location_id', sa.String(255)))
    op.create_index('ix_containers_placement', 'containers', ['location_id', 'layout_id'])
