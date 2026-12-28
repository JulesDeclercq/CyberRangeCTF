"""Add teams.is_open (F2: open teams anyone can join)

One column on teams: when true, students may join without an invite code.
A team is either open or invite-only (the app enforces this in
ctfx/teams.py — open teams get no invite code).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-27

Usage (from the project root):
    alembic upgrade head
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "teams",
        sa.Column("is_open", sa.Boolean(), server_default="0", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("teams", "is_open")