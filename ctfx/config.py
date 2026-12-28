"""CTFx configuration.

All settings come from environment variables (or a local `.env` file),
loaded with pydantic-settings. Copy `.env.example` to `.env` and adjust.
Nothing secret belongs in the source code.
"""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# Project root = the folder that contains ctfx/, migrations/ and alembic.ini.
PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Application settings, one entry per environment variable."""

    # MariaDB connection string, e.g.
    #   mysql+aiomysql://ctfx:secret@127.0.0.1:3306/ctfx?charset=utf8mb4
    database_url: str = "mysql+aiomysql://ctfx:changeme@127.0.0.1:3306/ctfx?charset=utf8mb4"

    # Secret used to sign session cookies. MUST be set to a long random
    # string in production — see README for how to generate one.
    secret_key: str = "dev-only-insecure-key-change-me"

    # Only these email domains may register (whitelist from arch doc §3.2).
    # Comma-separated in .env, e.g. "vives.be,student.vives.be".
    vives_domains: str = "vives.be"

    # Where uvicorn listens (used by the `python -m ctfx` helper).
    host: str = "127.0.0.1"
    port: int = 9000

    # Session cookie behaviour.
    session_cookie_name: str = "ctfx_session"
    session_max_age_seconds: int = 60 * 60 * 24 * 14  # two weeks

    # --- F4 orchestrator ---------------------------------------------------
    # Docker is driven through the CLI (no SDK), so the only requirement is a
    # working binary. With rootless Docker running as `docker-runner` there is
    # no sudo and no socket plumbing needed.
    docker_bin: str = "docker"

    # Default timeout for a single docker command (seconds).
    docker_command_timeout: int = 30

    # Longer timeout for the commands that can block: `run` and `pull`, which
    # may have to fetch an image from a registry first.
    docker_launch_timeout: int = 180

    # How often the background poller reconciles the database with docker.
    orchestrator_poll_seconds: int = 30

    # --- container hardening ------------------------------------------------
    # Passed to every `docker run` of a challenge container. A player gets a
    # shell inside each of these, so they must not be able to fork-bomb the
    # host or OOM it. Set a value to the empty/zero equivalent below to switch
    # an individual guard off.
    container_drop_caps: bool = True
    # Capabilities re-added after `--cap-drop ALL`. `useradd` has to chown the
    # new /etc/shadow line and the new home directory, and under a rootless
    # user namespace both need CAP_CHOWN and CAP_FOWNER; without them every
    # launch dies with "useradd: failure while writing changes to
    # /etc/shadow". Neither can cross the user-namespace boundary or exhaust
    # the host, so re-adding them does not weaken the guarantee above.
    container_keep_caps: list[str] = ["CHOWN", "FOWNER"]
    container_no_new_privileges: bool = True
    # 0 disables the limit. 512 leaves plenty of room for a Flask app plus a
    # handful of student shells while still bounding a fork bomb.
    container_pids_limit: int = 512
    # Empty string disables the limit. Generous on purpose: the challenges are
    # file-and-database puzzles, so this only catches a genuine runaway.
    container_memory_limit: str = "1g"

    # --- F5 webterminal / notifications -------------------------------------
    # A webterminal WebSocket that sees no client activity for this long is
    # closed (idle protection against forgotten tabs).
    terminal_idle_timeout_seconds: int = 30 * 60

    # Hard cap on concurrently open webterminals per team.
    terminal_max_per_team: int = 5

    # Maximum players in one team. Registration into an open team and the
    # self-join route both refuse past this number; an operator may still move
    # people by hand, so a class that grew mid-event is never locked out.
    team_max_members: int = 8

    model_config = SettingsConfigDict(
        # .env lives in the project root, next to alembic.ini.
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",  # tolerate extra variables in the environment
    )

    @property
    def vives_domain_set(self) -> set[str]:
        """The domain whitelist as a normalised lowercase set."""
        return {
            d.strip().lstrip("@").lower()
            for d in self.vives_domains.split(",")
            if d.strip()
        }


@lru_cache
def get_settings() -> Settings:
    """Return the (cached) settings object."""
    return Settings()
