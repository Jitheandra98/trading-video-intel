"""strategy lab experiment registry

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-24
"""
from alembic import op
import sqlalchemy as sa


revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'lab_runs',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('kind', sa.String(length=16), nullable=False),
        sa.Column('hypothesis_id', sa.String(length=32), nullable=True),
        sa.Column('rule_label', sa.String(length=256), nullable=True),
        sa.Column('spec_hash', sa.String(length=32), nullable=False),
        sa.Column('spec', sa.JSON(), nullable=False),
        sa.Column('dataset_id', sa.String(length=32), nullable=False),
        sa.Column('instrument', sa.String(length=16), nullable=False),
        sa.Column('params', sa.JSON(), nullable=False),
        sa.Column('n_variants', sa.Integer(), nullable=False),
        sa.Column('periods_read', sa.JSON(), nullable=False),
        sa.Column('holdout_opened', sa.Boolean(), nullable=False),
        sa.Column('dev_sharpe', sa.Float(), nullable=True),
        sa.Column('summary', sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('lab_runs', schema=None) as batch_op:
        batch_op.create_index('ix_lab_runs_created_at', ['created_at'], unique=False)
        batch_op.create_index('ix_lab_runs_hypothesis_id', ['hypothesis_id'], unique=False)
        batch_op.create_index('ix_lab_runs_spec_hash', ['spec_hash'], unique=False)
        batch_op.create_index('ix_lab_runs_dataset_id', ['dataset_id'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('lab_runs', schema=None) as batch_op:
        batch_op.drop_index('ix_lab_runs_dataset_id')
        batch_op.drop_index('ix_lab_runs_spec_hash')
        batch_op.drop_index('ix_lab_runs_hypothesis_id')
        batch_op.drop_index('ix_lab_runs_created_at')
    op.drop_table('lab_runs')
