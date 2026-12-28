"""CTFx data model (arch doc §3.3).

Nine tables, SQLAlchemy 2 style (Mapped/mapped_column). Schema changes go
through Alembic migrations in migrations/ — never edit a table by hand.

    users        account per student
    teams        4-ish student teams, joined with an invite code
    memberships  n:m between users and teams (with a role per membership)
    challenges   the catalogue (WEB-01, FOR-01, ...)
    instances    one running container per (challenge, team)
    flags        the answer strings belonging to a challenge
    submissions  every flag a user ever submitted
    audit_log    who did what, when (admin trail)
    notifications banner messages pushed to browsers via SSE
"""
import enum
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ctfx.database import Base


class Role(str, enum.Enum):
    """Platform roles (arch doc §3.2)."""

    player = "player"
    operator = "operator"  # admin


class TeamScope(str, enum.Enum):
    """Who may see/run a challenge (arch doc §3.3 notes)."""

    global_ = "global"
    per_team = "per_team"


class InstanceStatus(str, enum.Enum):
    """Lifecycle of one container (arch doc §3.4)."""

    pending = "pending"
    running = "running"
    stopped = "stopped"
    failed = "failed"


class MembershipRole(str, enum.Enum):
    """Role inside one team (member = ordinary team member)."""

    member = "member"
    lead = "lead"


class NotificationLevel(str, enum.Enum):
    info = "info"
    warning = "warning"


# --------------------------------------------------------------------------
# Users and teams
# --------------------------------------------------------------------------


class User(Base):
    """A student account. Passwords are argon2id hashes, never plain text."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    # Second password hash, in the format the challenge containers verify
    # ($6$ sha512-crypt). argon2id above is one-way, so the container password
    # cannot be derived from it. Empty when the user has no container password
    # yet, which provisioning treats as "no password" rather than failing.
    container_password_hash: Mapped[str] = mapped_column(
        String(255), default="", server_default=""
    )
    role: Mapped[Role] = mapped_column(
        Enum(Role), default=Role.player, server_default=Role.player.value
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.current_timestamp()
    )

    memberships: Mapped[list["Membership"]] = relationship(back_populates="user")


class Team(Base):
    """A CTF team. New users either join an open team, join via invite code,
    or start their own team (they then become its captain)."""

    __tablename__ = "teams"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), unique=True)
    invite_code: Mapped[str] = mapped_column(
        String(32), unique=True, index=True
    )  # e.g. "K7QM-4XPD"
    # When True, anyone may join this team WITHOUT an invite code (F2).
    # A team is either open or invite-only — enforced in ctfx/teams.py.
    is_open: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.current_timestamp()
    )

    memberships: Mapped[list["Membership"]] = relationship(back_populates="team")


class Membership(Base):
    """n:m link between a user and a team (scalability scaffold, arch doc §7).

    A user may belong to several teams; the role is per-membership.
    """

    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("user_id", "team_id", name="uq_user_team"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), index=True)
    role: Mapped[MembershipRole] = mapped_column(
        Enum(MembershipRole),
        default=MembershipRole.member,
        server_default=MembershipRole.member.value,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.current_timestamp()
    )

    user: Mapped["User"] = relationship(back_populates="memberships")
    team: Mapped["Team"] = relationship(back_populates="memberships")


# --------------------------------------------------------------------------
# Challenges, instances, flags, submissions
# --------------------------------------------------------------------------


class Challenge(Base):
    """One entry of the challenge catalogue (WEB-01, FOR-02, ...)."""

    __tablename__ = "challenges"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(64), index=True)
    team_scope: Mapped[TeamScope] = mapped_column(
        Enum(TeamScope),
        default=TeamScope.per_team,
        server_default=TeamScope.per_team.value,
    )
    docker_image: Mapped[str] = mapped_column(String(255), default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.current_timestamp()
    )

    instances: Mapped[list["Instance"]] = relationship(back_populates="challenge")
    flags: Mapped[list["Flag"]] = relationship(back_populates="challenge")


class Instance(Base):
    """One container of one challenge, running for one team (arch doc §3.4)."""

    __tablename__ = "instances"
    __table_args__ = (
        UniqueConstraint("challenge_id", "team_id", name="uq_challenge_team"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    challenge_id: Mapped[int] = mapped_column(
        ForeignKey("challenges.id"), index=True
    )
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), index=True)
    container_name: Mapped[str] = mapped_column(String(255))  # cyberrange-<code>-<team>
    # Seed of the per-team flag ladder baked into this container. Kept so a
    # restart regenerates the *same* flags instead of invalidating what the
    # team already found.
    launch_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[InstanceStatus] = mapped_column(
        Enum(InstanceStatus),
        default=InstanceStatus.pending,
        server_default=InstanceStatus.pending.value,
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    terminal_available: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0"
    )

    challenge: Mapped["Challenge"] = relationship(back_populates="instances")
    team: Mapped["Team"] = relationship()


class Flag(Base):
    """One rung of a challenge's flag ladder.

    A flag with ``team_id IS NULL`` is the *template*: its value is the
    operator-authored default and it is what submissions are matched against
    for challenges that are not seeded per team. A flag with a ``team_id``
    belongs to that team only — the controller generates the whole ladder
    per launch (challengecatalogus.md: "per team en per run een unieke set").

    ``points`` follows the catalogue rule *punten = vlagnummer*, so the
    hardest rung of a 10-flag ladder is worth 10 and a full clear is worth 55
    per team per challenge (1+2+...+10).
    """

    __tablename__ = "flags"
    __table_args__ = (
        UniqueConstraint(
            "challenge_id", "team_id", "position", name="uq_flag_slot"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    challenge_id: Mapped[int] = mapped_column(
        ForeignKey("challenges.id"), index=True
    )
    team_id: Mapped[int | None] = mapped_column(
        ForeignKey("teams.id"), nullable=True, index=True
    )
    flag_value: Mapped[str] = mapped_column(String(255))
    case_sensitive: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="1"
    )
    # Ladder position (1 = easiest). Also the points value.
    position: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    points: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    challenge: Mapped["Challenge"] = relationship(back_populates="flags")


class Submission(Base):
    """One submitted flag; `correct` drives scoring (F3).

    ``attempt_value`` records what the player actually typed, so a wrong
    guess is reviewable instead of being lost. ``flag_id`` points at the flag
    that was *matched*; on a wrong attempt it stays ``NULL`` rather than
    borrowing another flag's id, which would misattribute the attempt.
    """

    __tablename__ = "submissions"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    # The challenge that was attempted, recorded independently of `flag_id` so
    # a wrong guess still belongs to its challenge (and still shows in the
    # player's history) even though no flag matched.
    challenge_id: Mapped[int] = mapped_column(
        ForeignKey("challenges.id"), nullable=True, index=True
    )
    # ON DELETE SET NULL: a relaunch retires the old ladder, and the attempt
    # history must survive it instead of blocking the delete.
    flag_id: Mapped[int | None] = mapped_column(
        ForeignKey("flags.id", ondelete="SET NULL"), nullable=True, index=True
    )
    attempt_value: Mapped[str | None] = mapped_column(String(255), nullable=True)
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.current_timestamp()
    )
    correct: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")

    user: Mapped["User"] = relationship()
    flag: Mapped["Flag | None"] = relationship(passive_deletes=True)


# --------------------------------------------------------------------------
# Operations: audit trail and notifications
# --------------------------------------------------------------------------


class AuditLog(Base):
    """Admin/user action trail: who did what to which target, when."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True, index=True
    )  # NULL = system action
    action: Mapped[str] = mapped_column(String(64), index=True)  # e.g. "instance.start"
    target: Mapped[str] = mapped_column(String(255), default="")  # e.g. "instance:12"
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.current_timestamp(), index=True
    )

    user: Mapped["User | None"] = relationship()


class Notification(Base):
    """Banner message shown to all team members (SSE feed, arch doc §3.6)."""

    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    message: Mapped[str] = mapped_column(String(500))
    level: Mapped[NotificationLevel] = mapped_column(
        Enum(NotificationLevel),
        default=NotificationLevel.info,
        server_default=NotificationLevel.info.value,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.current_timestamp()
    )
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
