"""Forget the outputs kept in the store every account shared.

What the runs of a dataflow's owner and editors make is kept in the owner's
account, a folder for each output (``sandbox/util/results.py``). The entries
kept before name outputs that are in no account, so none of them stays, and
each node makes its output again at its next run. What they named goes with the
sweep of the sandbox's store (``runs/kept.sweep_store``) and of the runs' folders
(``runs/kept.sweep_kept_media``), as what any run left that no entry names. A
saved output stays: it is a file of the Data Catalog.

Revision ID: a2b3c4d5e6f7
Revises: f0a1b2c3d4e5
Create Date: 2026-12-25 00:00:00.000000
"""
from alembic import op

revision = "a2b3c4d5e6f7"
down_revision = "f0a1b2c3d4e5"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("DELETE FROM kept_step_output")
