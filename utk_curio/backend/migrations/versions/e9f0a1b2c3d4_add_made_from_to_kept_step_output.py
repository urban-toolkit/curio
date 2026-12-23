"""Add what made a kept output.

A reopened dataflow shows each node its last result, marked out of date when
something it was made from changed since (``runs/reopen.py``). The column
holds a digest of the step that made it and of what made each of its inputs
(``runs/kept.made_from``), since every run names its output anew. Empty for an
entry kept before, which only its key finds, and for a dashboard viewer's.

Revision ID: e9f0a1b2c3d4
Revises: d8e9f0a1b2c3
Create Date: 2026-12-23 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "e9f0a1b2c3d4"
down_revision = "d8e9f0a1b2c3"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("kept_step_output", schema=None) as batch_op:
        batch_op.add_column(sa.Column("made_from", sa.String(length=64), nullable=True))
