"""market datasets can live in the Parquet market lake

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-25
"""
from alembic import op
import sqlalchemy as sa


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('market_datasets', schema=None) as batch_op:
        batch_op.add_column(sa.Column('storage', sa.String(length=16), nullable=False, server_default='sqlite'))
        batch_op.add_column(sa.Column('lake_symbol', sa.String(length=32), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('market_datasets', schema=None) as batch_op:
        batch_op.drop_column('lake_symbol')
        batch_op.drop_column('storage')
