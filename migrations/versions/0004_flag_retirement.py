"""Retire flags instead of orphaning submissions

Relaunching a stopped instance regenerates the team's ladder, which retires the
previous flag rows. Those rows are referenced by ``submissions.flag_id``, and
MariaDB refused both the delete (FK error 1451, surfaced as an HTTP 500 on the
player-facing restart) and an insert-first ordering (``uq_flag_slot`` would
collide on the same challenge/team/position slot).

``ON DELETE SET NULL`` on ``submissions.flag_id`` breaks the deadlock: the old
rows go away, the attempt history stays, and only the now-meaningless pointer
is dropped. ``challenge_id`` and ``attempt_value`` already carry everything a
review needs.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-28

Usage (from the project root):
    alembic upgrade head
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint("submissions_ibfk_2", "submissions", type_="foreignkey")
    op.create_foreign_key(
        "submissions_ibfk_2",
        "submissions",
        "flags",
        ["flag_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    # Restore RESTRICT, but only if no history would be orphaned by it.
    op.drop_constraint("submissions_ibfk_2", "submissions", type_="foreignkey")
    op.create_foreign_key(
        "submissions_ibfk_2", "submissions", "flags", ["flag_id"], ["id"]
    )