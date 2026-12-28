"""Initial CTFx schema (arch doc §3.3)

Nine tables: users, teams, memberships, challenges, instances, flags,
submissions, audit_log, notifications.

Revision ID: 0001
Revises:
Create Date: 2026-06-01 12:00:00.000000

Hand-written to match models.py exactly. For future changes use:
    alembic revision --autogenerate -m "describe change"
    alembic upgrade head
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Enum values must stay in sync with the str-enums in ctfx/models.py.
# Plain sa.Enum renders as a native MariaDB ENUM('a','b') column.
USER_ROLE = sa.Enum("player", "operator", name="role")
MEMBERSHIP_ROLE = sa.Enum("member", "lead", name="membership_role")
TEAM_SCOPE = sa.Enum("global", "per_team", name="team_scope")
INSTANCE_STATUS = sa.Enum(
    "pending", "running", "stopped", "failed", name="instance_status"
)
NOTIFICATION_LEVEL = sa.Enum("info", "warning", name="notification_level")


def upgrade() -> None:
    # --- users and teams ---------------------------------------------------
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("username", sa.String(64), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("role", USER_ROLE, server_default="player", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)
    op.create_index("ix_users_username", "users", ["username"], unique=True)

    op.create_table(
        "teams",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("invite_code", sa.String(32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    op.create_index("ix_teams_invite_code", "teams", ["invite_code"], unique=True)

    op.create_table(
        "memberships",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column(
            "user_id", sa.Integer(),
            sa.ForeignKey("users.id"), nullable=False,
        ),
        sa.Column(
            "team_id", sa.Integer(),
            sa.ForeignKey("teams.id"), nullable=False,
        ),
        sa.Column("role", MEMBERSHIP_ROLE, server_default="member", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "team_id", name="uq_user_team"),
    )
    op.create_index("ix_memberships_user_id", "memberships", ["user_id"])
    op.create_index("ix_memberships_team_id", "memberships", ["team_id"])

    # --- challenge catalogue ------------------------------------------------
    op.create_table(
        "challenges",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("code", sa.String(32), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("category", sa.String(64), nullable=False),
        sa.Column(
            "team_scope", TEAM_SCOPE, server_default="per_team", nullable=False
        ),
        sa.Column("docker_image", sa.String(255), nullable=False),
        sa.Column("auto_start", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default="1", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_challenges_code", "challenges", ["code"], unique=True)
    op.create_index("ix_challenges_category", "challenges", ["category"])

    op.create_table(
        "instances",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column(
            "challenge_id", sa.Integer(),
            sa.ForeignKey("challenges.id"), nullable=False,
        ),
        sa.Column(
            "team_id", sa.Integer(),
            sa.ForeignKey("teams.id"), nullable=False,
        ),
        sa.Column("container_name", sa.String(255), nullable=False),
        sa.Column(
            "status", INSTANCE_STATUS, server_default="pending", nullable=False
        ),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("stopped_at", sa.DateTime(), nullable=True),
        sa.Column(
            "terminal_available", sa.Boolean(), server_default="0", nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("challenge_id", "team_id", name="uq_challenge_team"),
    )
    op.create_index("ix_instances_challenge_id", "instances", ["challenge_id"])
    op.create_index("ix_instances_team_id", "instances", ["team_id"])

    op.create_table(
        "flags",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column(
            "challenge_id", sa.Integer(),
            sa.ForeignKey("challenges.id"), nullable=False,
        ),
        sa.Column("flag_value", sa.String(255), nullable=False),
        sa.Column(
            "case_sensitive", sa.Boolean(), server_default="1", nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_flags_challenge_id", "flags", ["challenge_id"])

    op.create_table(
        "submissions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column(
            "user_id", sa.Integer(),
            sa.ForeignKey("users.id"), nullable=False,
        ),
        sa.Column(
            "flag_id", sa.Integer(),
            sa.ForeignKey("flags.id"), nullable=False,
        ),
        sa.Column(
            "submitted_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "correct", sa.Boolean(), server_default="0", nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_submissions_user_id", "submissions", ["user_id"])
    op.create_index("ix_submissions_flag_id", "submissions", ["flag_id"])

    # --- operations ----------------------------------------------------------
    op.create_table(
        "audit_log",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column(
            "user_id", sa.Integer(),
            sa.ForeignKey("users.id"), nullable=True,
        ),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("target", sa.String(255), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_audit_log_user_id", "audit_log", ["user_id"])
    op.create_index("ix_audit_log_action", "audit_log", ["action"])
    op.create_index("ix_audit_log_created_at", "audit_log", ["created_at"])

    op.create_table(
        "notifications",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("message", sa.String(500), nullable=False),
        sa.Column(
            "level", NOTIFICATION_LEVEL, server_default="info", nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "active", sa.Boolean(), server_default="1", nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("notifications")
    op.drop_table("audit_log")
    op.drop_table("submissions")
    op.drop_table("flags")
    op.drop_table("instances")
    op.drop_table("challenges")
    op.drop_table("memberships")
    op.drop_table("teams")
    op.drop_table("users")