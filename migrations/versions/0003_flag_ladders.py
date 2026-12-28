"""Per-team flag ladders, points and reviewable attempts

Implements the flag model from docs/deliverables/challengecatalogus.md:

* ``flags.team_id``      NULL = operator-authored template, set = this team's
                         generated copy of the ladder.
* ``flags.position``     ladder rung, 1 (easiest) .. 10.
* ``flags.points``       "punten = vlagnummer", so a full clear is 55 per team.
* ``instances.launch_id`` salt the ladder is derived from, so a relaunch
                         reproduces the same flags instead of invalidating
                         what a team already found.
* ``submissions.challenge_id`` + ``submissions.attempt_value`` so a wrong
                         guess is attributable and reviewable even though no
                         flag matched.

``submissions.flag_id`` becomes nullable for the same reason: a wrong attempt
no longer borrows another flag's id as a stand-in pointer.

MariaDB cannot add several columns in one ALTER, so each gets its own op.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-27

Usage (from the project root):
    alembic upgrade head
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # --- flags: per-team copy of the ladder -------------------------------
    op.add_column(
        "flags",
        sa.Column("team_id", sa.Integer(), nullable=True),
    )
    op.add_column(
        "flags",
        sa.Column("position", sa.Integer(), server_default="1", nullable=False),
    )
    op.add_column(
        "flags",
        sa.Column("points", sa.Integer(), server_default="0", nullable=False),
    )
    op.create_index("ix_flags_team_id", "flags", ["team_id"])
    # Existing rows are templates: points start at 0 so the scoreboard does not
    # invent credit for flags nobody earned.
    op.create_unique_constraint("uq_flag_slot", "flags", ["challenge_id", "team_id", "position"])

    # --- instances: stable salt per launch --------------------------------
    op.add_column(
        "instances",
        sa.Column("launch_id", sa.Integer(), nullable=True),
    )

    # --- submissions: what was attempted, and which challenge -------------
    op.add_column(
        "submissions",
        sa.Column("challenge_id", sa.Integer(), nullable=True),
    )
    op.add_column(
        "submissions",
        sa.Column("attempt_value", sa.String(length=255), nullable=True),
    )
    op.create_index("ix_submissions_challenge_id", "submissions", ["challenge_id"])

    # Backfill the challenge pointer for existing rows so history keeps working.
    op.execute(
        "UPDATE submissions s JOIN flags f ON f.id = s.flag_id "
        "SET s.challenge_id = f.challenge_id"
    )
    op.execute("UPDATE submissions SET attempt_value = '' WHERE attempt_value IS NULL")

    # flag_id may now be NULL (a wrong attempt matches nothing).
    op.alter_column("submissions", "flag_id", existing_type=sa.Integer(), nullable=True)


def downgrade() -> None:
    # Wrong attempts have no flag to point at; drop them rather than guess.
    op.execute("DELETE FROM submissions WHERE flag_id IS NULL")
    op.alter_column("submissions", "flag_id", existing_type=sa.Integer(), nullable=False)

    op.drop_index("ix_submissions_challenge_id", table_name="submissions")
    op.drop_column("submissions", "attempt_value")
    op.drop_column("submissions", "challenge_id")

    op.drop_column("instances", "launch_id")

    op.drop_constraint("uq_flag_slot", "flags", type_="unique")
    op.drop_index("ix_flags_team_id", table_name="flags")
    op.drop_column("flags", "points")
    op.drop_column("flags", "position")
    op.drop_column("flags", "team_id")
