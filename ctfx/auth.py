"""CTFx authentication (arch doc §3.2).

Pieces:
  * argon2id password hashing (argon2-cffi)
  * signed session cookies (itsdangerous) — no server-side session store
  * `session_middleware` — reads the cookie on every request and injects
    `request.state.user` (None when not logged in)
  * `require_role()` — decorator guarding operator-only routes
  * `require_login()` — decorator for player-facing routes (F2)
  * `generate_invite_code()` — random team invite codes (shared with teams.py)
  * /register, /login, /logout routes (full F2 registration + team flow)
"""
import functools
import re
import secrets
import string
from urllib.parse import quote

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ctfx.config import PROJECT_ROOT, get_settings
from ctfx.database import SessionLocal, get_db
from ctfx.models import Membership, MembershipRole, Role, Team, User

# argon2id is the default type of argon2-cffi's PasswordHasher.
_ph = PasswordHasher()

# Resolved lazily on first use: the container-password hasher.
_crypt_fn = None
_crypt_checked = False

_settings = get_settings()

# Signs session payloads ("user:<id>") with the app secret.
_serializer = URLSafeTimedSerializer(_settings.secret_key, salt="ctfx-session")

router = APIRouter()
templates = Jinja2Templates(directory=PROJECT_ROOT / "ctfx" / "templates")

# Sanity checks on registration input.
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")


# --------------------------------------------------------------------------
# Passwords
# --------------------------------------------------------------------------


def hash_password(password: str) -> str:
    """Hash a password with argon2id. Returns the full hash string."""
    return _ph.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Check a password against its argon2id hash. Never raises.

    Only argon2id is understood. Anything else — in particular the `$6$`
    container hash, which argon2 reports as :class:`InvalidHashError` — comes
    back as ``False`` rather than raising. Use :func:`verify_crypt_sha512` for
    those, or you will read a valid container password as a wrong password.
    """
    try:
        return _ph.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def _load_crypt():
    """Return a ``crypt(password, setting) -> str`` callable, or ``None``.

    Resolved once: loading the library on every signup is pointless work.
    """
    global _crypt_fn, _crypt_checked
    if _crypt_checked:
        return _crypt_fn
    _crypt_checked = True
    try:
        import ctypes
        import ctypes.util

        libc = ctypes.CDLL(
            ctypes.util.find_library("crypt") or "libcrypt.so.1"
        )
        libc.crypt.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        libc.crypt.restype = ctypes.c_char_p

        def fn(password: str, setting: str) -> str:
            digest = libc.crypt(password.encode(), setting.encode())
            if not digest:
                raise RuntimeError("libc crypt returned NULL")
            return digest.decode()
    except (OSError, AttributeError):
        return None
    _crypt_fn = fn
    return _crypt_fn


def crypt_available() -> bool:
    """Whether this host can hash container passwords (Linux/glibc)."""
    return _load_crypt() is not None


def crypt_sha512(password: str, salt: str | None = None) -> str:
    """Hash a password with SHA-512 crypt for the challenge containers.

    The container images are Debian 13 and verify passwords with glibc crypt,
    while the site verifies with argon2id. The two formats are not
    interchangeable and argon2id is one-way, so the container password cannot
    be recovered from ``User.password_hash`` — a second hash is computed here
    at signup.

    ``$6$`` (sha512-crypt) is used rather than yescrypt because it is the
    format ``chpasswd -e`` accepts everywhere and needs no extra binaries.

    glibc's ``crypt(3)`` is called through ``ctypes`` rather than shelling out.
    Two reasons, both measured on the VM:

    * ``openssl passwd -6`` takes the password as a command-line argument, which
      is readable by every local process through ``/proc/<pid>/cmdline``.
    * ``openssl`` 3.5.10 does **not** read the password from stdin, so it cannot
      be invoked with the secret on a pipe either.

    ``crypt`` was removed from the Python 3.13 standard library, hence ctypes.

    Raises :class:`RuntimeError` if libc crypt is unreachable, so a user can
    never end up with a container account that has no password. (This only
    bites on non-glibc hosts such as the Windows dev box; the app runs on the
    Linux VM.)
    """
    fn = _load_crypt()
    if fn is None:
        raise RuntimeError(
            "libc crypt is unavailable on this host; cannot hash a container "
            "password. CTFx must run on Linux/glibc."
        )
    if salt is None:
        salt = "".join(
            secrets.choice(string.ascii_letters + string.digits) for _ in range(16)
        )
    return fn(password, f"$6${salt}")


def verify_crypt_sha512(password_hash: str, password: str) -> bool:
    """Check a password against a `$6$` (sha512-crypt) hash. Never raises.

    This is the counterpart to :func:`verify_password` for
    ``User.container_password_hash``. ``verify_password`` cannot answer for
    those: argon2 rejects a non-argon2 string, and that rejection is swallowed
    into ``False`` — which would make a perfectly good container password look
    wrong.

    Returns ``False`` rather than raising when libc crypt is unavailable, so
    callers never need to guard the call.
    """
    if not password_hash.startswith("$6$"):
        return False
    fn = _load_crypt()
    if fn is None:
        return False
    try:
        # Re-hash with the stored setting (salt included); crypt compares the
        # full strings, so an equal result means the password matched.
        return fn(password, password_hash) == password_hash
    except (RuntimeError, ValueError, UnicodeEncodeError):
        return False


# --------------------------------------------------------------------------
# Session cookie (signed, stateless)
# --------------------------------------------------------------------------


def make_session_cookie(user_id: int) -> str:
    """Create the signed value for the session cookie."""
    return _serializer.dumps(f"user:{user_id}")


def read_session_cookie(value: str | None) -> int | None:
    """Return the user id encoded in a session cookie, or None."""
    if not value:
        return None
    try:
        payload = _serializer.loads(
            value, max_age=_settings.session_max_age_seconds
        )
    except (BadSignature, SignatureExpired):
        return None
    if not payload.startswith("user:"):
        return None
    try:
        return int(payload.split(":", 1)[1])
    except ValueError:
        return None


def set_session_cookie(response, user_id: int) -> None:
    """Attach a signed, httpOnly session cookie to a response."""
    response.set_cookie(
        key=_settings.session_cookie_name,
        value=make_session_cookie(user_id),
        max_age=_settings.session_max_age_seconds,
        httponly=True,   # JavaScript cannot read it (XSS mitigation)
        samesite="lax",  # CSRF mitigation for top-level navigation
        path="/",
    )


def clear_session_cookie(response) -> None:
    response.delete_cookie(_settings.session_cookie_name, path="/")


# --------------------------------------------------------------------------
# Middleware: inject request.state.user on every request
# --------------------------------------------------------------------------


async def session_middleware(request: Request, call_next):
    """Read the session cookie, load the user, attach it to the request.

    `request.state.user` is always present afterwards: a User object or None.
    """
    request.state.user = None
    cookie = request.cookies.get(_settings.session_cookie_name)
    user_id = read_session_cookie(cookie)
    if user_id is not None:
        # Open a short-lived session just to resolve the user.
        async with SessionLocal() as db:
            user = (
                await db.execute(select(User).where(User.id == user_id))
            ).scalar_one_or_none()
        if user is not None:
            request.state.user = user
    return await call_next(request)


# --------------------------------------------------------------------------
# Role guard
# --------------------------------------------------------------------------


def require_role(role: Role | str):
    """Decorator: allow only users with the given role.

    Usage:
        @router.get("/admin")
        @require_role("operator")
        async def admin(request: Request): ...

    Redirects guests to /login; returns 403 for wrong role.
    """
    expected = Role(role)

    def decorator(func):
        # functools.wraps copies __wrapped__, so inspect.signature (and
        # therefore FastAPI's dependency resolution) sees the original
        # function's parameters — dependencies keep working.
        @functools.wraps(func)
        async def wrapper(request: Request, *args, **kwargs):
            user = getattr(request.state, "user", None)
            if user is None:
                return RedirectResponse("/login", status_code=303)
            if user.role != expected:
                raise HTTPException(status_code=403, detail="Operator access only")
            return await func(request, *args, **kwargs)

        return wrapper

    return decorator


def require_login(func):
    """Decorator: any logged-in user may pass (F2 player routes).

    Same pattern as `require_role` — wraps the view so FastAPI still sees
    the original signature and its dependencies.
    """

    @functools.wraps(func)
    async def wrapper(request: Request, *args, **kwargs):
        if getattr(request.state, "user", None) is None:
            return RedirectResponse("/login", status_code=303)
        return await func(request, *args, **kwargs)

    return wrapper


# --------------------------------------------------------------------------
# Helpers shared by the routes
# --------------------------------------------------------------------------


def _allowed_email_domain(email: str) -> bool:
    """True when the email's domain is on the whitelist or a subdomain of it.

    "vives.be" allows jan@vives.be AND jan@student.vives.be.
    """
    domain = email.rsplit("@", 1)[-1].lower()
    for allowed in _settings.vives_domain_set:
        if domain == allowed or domain.endswith("." + allowed):
            return True
    return False


async def _render(request: Request, template: str, **context):
    return templates.TemplateResponse(request, template, context)


def generate_invite_code() -> str:
    """Random human-friendly invite code, e.g. 'K7QM-4XPD'.

    Shared with teams.py — ambiguous characters (0/O, 1/I) are filtered out.
    """
    pool = [c for c in string.ascii_uppercase + string.digits if c not in "O0I1"]
    raw = "".join(secrets.choice(pool) for _ in range(8))
    return f"{raw[:4]}-{raw[4:]}"


async def unique_team_name(base: str, db: AsyncSession) -> str:
    """Return `base`, or `base-2`, `base-3`, ... when already taken.

    Team names are unique in the database, so a fresh personal team for
    "jane" may have to become "jane-team-2" when that name exists.
    """
    candidate = base
    suffix = 1
    while True:
        taken = (
            await db.execute(select(Team).where(Team.name == candidate))
        ).scalar_one_or_none()
        if taken is None:
            return candidate
        suffix += 1
        candidate = f"{base}-{suffix}"


async def member_count(db: AsyncSession, team_id: int) -> int:
    """How many users are currently in one team."""
    return (
        await db.execute(
            select(func.count())
            .select_from(Membership)
            .where(Membership.team_id == team_id)
        )
    ).scalar_one()


def team_is_full(members: int) -> bool:
    """Whether a team has reached the configured player cap."""
    return members >= _settings.team_max_members


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------


@router.get("/register")
async def register_page(request: Request, db: AsyncSession = Depends(get_db)):
    """Show the registration form.

    Also tells the visitor what happens when they leave the invite-code
    field empty: join an open team (when the operator made one) or start
    their own team as captain.
    """
    open_team = (
        await db.execute(
            select(Team.name).where(Team.is_open == True).order_by(Team.id).limit(1)  # noqa: E712
        )
    ).scalar_one_or_none()
    return await _render(
        request,
        "register.html",
        user=request.state.user,
        open_team=open_team,
    )


@router.post("/register")
async def register(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Create an account and assign it to a team (F2 flow).

    Team assignment, in order:
      1. an invite code was given  → join that team (as member)
      2. no code, an open team exists → join the first open team
      3. no code, no open team     → a fresh personal team is created and
                                     the user becomes its captain (lead)

    On success the user is logged in straight away and sent to /dashboard.
    """
    form = await request.form()
    email = (form.get("email") or "").strip().lower()
    username = (form.get("username") or "").strip()
    password = form.get("password") or ""
    invite_code = (form.get("invite_code") or "").strip().upper()

    # --- validation -------------------------------------------------------
    errors: list[str] = []
    if not _EMAIL_RE.match(email) or not _allowed_email_domain(email):
        errors.append("Use an email address from the allowed school domain.")
    if not _USERNAME_RE.match(username):
        errors.append("Username: 3-32 characters, letters/digits/_-.")
    if len(password) < 8:
        errors.append("Password must be at least 8 characters.")

    if not errors:
        existing = (
            await db.execute(
                select(User).where(
                    (User.email == email) | (User.username == username)
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            errors.append("Email or username is already in use.")

    if errors:
        # Re-show the form with the entered values so nothing is retyped.
        return await _render(
            request,
            "register.html",
            user=None,
            errors=errors,
            form={"email": email, "username": username, "invite_code": invite_code},
        )

    # --- resolve the team BEFORE writing anything --------------------------
    membership_role = MembershipRole.member
    team = None
    open_team_full = False

    if invite_code:
        # Case 1: explicit invite code — the team must exist and not be open.
        team = (
            await db.execute(
                select(Team).where(Team.invite_code == invite_code)
            )
        ).scalar_one_or_none()
        if team is None:
            return await _render(
                request,
                "register.html",
                user=None,
                errors=["Unknown invite code."],
                form={"email": email, "username": username, "invite_code": invite_code},
            )
        if team_is_full(await member_count(db, team.id)):
            return await _render(
                request,
                "register.html",
                user=None,
                errors=[
                    f"{team.name} is full ({_settings.team_max_members} players "
                    "max). Ask an operator to move you to another team."
                ],
                form={"email": email, "username": username, "invite_code": invite_code},
            )
    else:
        # Case 2: no code — fall back to an open team if the operator made one.
        # Full open teams are skipped so the cap cannot be bypassed by
        # registering without an invite code.
        open_teams = (
            await db.execute(
                select(Team).where(Team.is_open == True).order_by(Team.id)  # noqa: E712
            )
        ).scalars().all()
        for candidate in open_teams:
            if not team_is_full(
                await member_count(db, candidate.id)
            ):
                team = candidate
                break
        else:
            team = None
            open_team_full = bool(open_teams)

    if team is None:
        if open_team_full:
            # Every open team is at the cap: refuse instead of quietly making
            # a personal team, which would fragment the class into solo teams.
            return await _render(
                request,
                "register.html",
                user=None,
                errors=[
                    "Every open team is full "
                    f"({_settings.team_max_members} players max). Ask an "
                    "operator for an invite code to a team with space."
                ],
                form={"email": email, "username": username, "invite_code": invite_code},
            )
        # Case 3: no code and no open team → create a personal team; the
        # registrant becomes its captain ("lead" in the membership role).
        team = Team(
            name=await unique_team_name(f"{username}-team", db),
            invite_code=generate_invite_code(),
        )
        db.add(team)
        await db.flush()  # assigns team.id
        membership_role = MembershipRole.lead

    # --- create user + membership ------------------------------------------
    user = User(
        email=email,
        username=username,
        password_hash=hash_password(password),
        container_password_hash=crypt_sha512(password),
        role=Role.player,
    )
    db.add(user)
    await db.flush()  # assigns user.id

    db.add(
        Membership(
            user_id=user.id, team_id=team.id, role=membership_role
        )
    )
    await db.commit()

    response = RedirectResponse("/dashboard", status_code=303)
    set_session_cookie(response, user.id)
    return response


@router.get("/login")
async def login_page(request: Request, error: str | None = None):
    """Show the login form."""
    return await _render(request, "login.html", user=request.state.user, error=error)


@router.post("/login")
async def login(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Verify credentials and set a signed session cookie."""
    form = await request.form()
    email = (form.get("email") or "").strip().lower()
    password = form.get("password") or ""

    user = (
        await db.execute(select(User).where(User.email == email))
    ).scalar_one_or_none()

    if user is None or not verify_password(user.password_hash, password):
        # Same message for both cases: do not leak which accounts exist.
        return await _render(
            request, "login.html", user=None, error="Wrong email address or password."
        )

    # --- F5: audit trail — record the login itself --------------------------
    # Imported lazily: audit.py imports this module for `require_role`.
    try:
        from ctfx.audit import log_audit

        await log_audit(user.id, "auth.login", f"user:{user.id}")
    except Exception:  # pragma: no cover - never break the login flow
        pass

    response = RedirectResponse("/dashboard", status_code=303)
    set_session_cookie(response, user.id)
    return response


@router.get("/logout")
async def logout(request: Request):
    """Clear the session cookie."""
    response = RedirectResponse("/login", status_code=303)
    clear_session_cookie(response)
    return response
