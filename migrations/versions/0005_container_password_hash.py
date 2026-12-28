"""Add users.container_password_hash

The challenge containers verify passwords with glibc crypt while the site verifies
with argon2id. argon2id is one-way, so the container password cannot be recovered
from `users.password_hash`; a second hash in the container's own format is stored
alongside it.

Existing rows get an empty string, which provisioning reads as "no password" — the
webterminal execs into the container as the user, so no login prompt ever appears.
Such users simply cannot `su` inside a container until they change their password.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-28

Usage (from the project root):
    alembic upgrade head
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0005"
down_revision: Union[str, None] = "0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "container_password_hash",
            sa.String(length=255),
            server_default="",
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "container_password_hash")