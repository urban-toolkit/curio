"""Add what a run's step read.

A step of a run on the server keeps the end of what it printed, which can
hold the rows of the datasets it read, and the dataflow's owner reads the
runs of the editors she invited (``runs/service.py``). The step's record
keeps what its run read (``execution/run_text.reads``): someone other than
the run's starter reads what the step printed only when they can read every
dataset it read. Empty, not known, for every step recorded before, whose
text stays its starter's.

Revision ID: d8e9f0a1b2c3
Revises: c7d8e9f0a1b2
Create Date: 2026-11-29 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "d8e9f0a1b2c3"
down_revision = "c7d8e9f0a1b2"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("dataflow_run_step", schema=None) as batch_op:
        batch_op.add_column(sa.Column("reads", sa.Text(), nullable=True))
