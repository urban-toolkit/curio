"""Add what the run that made a kept output had read.

What a run printed reaches another member of its dataflow only when they can
read every dataset the run read, those of the runs whose outputs it read
included (``execution/run_text.py``). An invited editor's run is recorded in
no runtime journal, so its kept output says what it had read, as a run's step
does (``d8e9f0a1b2c3``). Empty, not known, for an entry kept before.

Revision ID: f0a1b2c3d4e5
Revises: e9f0a1b2c3d4
Create Date: 2026-12-24 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "f0a1b2c3d4e5"
down_revision = "e9f0a1b2c3d4"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("kept_step_output", schema=None) as batch_op:
        batch_op.add_column(sa.Column("reads", sa.Text(), nullable=True))
