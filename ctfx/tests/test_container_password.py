"""Container-password hashing (the signup password == the container password).

The site verifies with argon2id; the challenge containers verify with glibc
crypt. argon2id is one-way, so the container password cannot be derived from
`users.password_hash` — a second hash is captured at signup instead.

The real-crypt test is skipped where the platform has no `crypt` (the Windows
dev box); on the Linux VM it runs and is the one that proves the hash format
the containers actually accept.
"""
import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select

from ctfx.app import app
from ctfx.auth import crypt_available, crypt_sha512, verify_password
from ctfx.models import User

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test", follow_redirects=False
    ) as http:
        yield http


async def test_signup_stores_a_container_hash_alongside_argon2id(client, db):
    """One password in, two hashes out — in two different, needed formats."""
    response = await client.post(
        "/register",
        data={
            "email": "dubbel@vives.be",
            "username": "dubbel",
            "password": "Wachtwoord1!",
        },
    )
    assert response.status_code == 303

    user = (
        await db.execute(select(User).where(User.username == "dubbel"))
    ).scalar_one()

    # The site hash stays argon2id and still verifies the submitted password.
    assert user.password_hash.startswith("$argon2")
    assert verify_password(user.password_hash, "Wachtwoord1!")

    # The container hash is a separate value, not the argon2id one.
    assert user.container_password_hash
    assert user.container_password_hash != user.password_hash
    assert user.container_password_hash.startswith("$6$")


@pytest.mark.skipif(not crypt_available(), reason="no glibc crypt on this platform")
def test_container_hash_is_sha512crypt_with_a_random_salt():
    """The hash must be the one `chpasswd -e` accepts inside a Debian container.

    `$6$<salt>$<digest>` is the sha512-crypt layout; anything else would be
    rejected by chpasswd or stored as a literal string.
    """
    digest = crypt_sha512("Wachtwoord1!", salt="deadbeef")
    parts = digest.split("$")
    assert parts[1] == "6"
    assert parts[2] == "deadbeef"
    assert len(parts[3]) > 20

    # Same password, different salt: a fixed salt would let one crack reveal
    # every player's container password.
    other = crypt_sha512("Wachtwoord1!")
    assert other.split("$")[2] != "deadbeef"
    assert crypt_sha512("Wachtwoord1!") != other


@pytest.mark.skipif(not crypt_available(), reason="no glibc crypt on this platform")
def test_container_hash_verifies_against_a_real_crypt():
    """The container hash must *verify*, not merely look right.

    Checking the `$6$` shape alone would miss a hash that no `chpasswd -e`
    would accept. This round-trips through the real libc crypt(3), the same
    library the containers use, and covers the asymmetry that makes
    `verify_password` unusable on these values.
    """
    from ctfx.auth import verify_crypt_sha512

    digest = crypt_sha512("Wachtwoord1!")
    assert verify_crypt_sha512(digest, "Wachtwoord1!")
    assert not verify_crypt_sha512(digest, "Wachtwoord2!")

    # The argon2-only helper must NOT be used on container hashes: it answers
    # False for a valid one, which is how a correct hash reads as a bug.
    assert not verify_password(digest, "Wachtwoord1!")


@pytest.mark.skipif(not crypt_available(), reason="no glibc crypt on this platform")
def test_verify_crypt_sha512_rejects_foreign_and_broken_hashes():
    """A non-crypt hash must read as `False`, not raise or accidentally pass."""
    from ctfx.auth import verify_crypt_sha512

    assert not verify_crypt_sha512("", "Wachtwoord1!")
    assert not verify_crypt_sha512("Wachtwoord1!", "Wachtwoord1!")
    assert not verify_crypt_sha512("$argon2id$v=19$m=65536,t=3,p=4$abc$def", "x")


async def test_container_hash_is_a_string_not_null(client, db):
    """Pre-existing accounts keep an empty hash; provisioning reads it as `""`."""
    response = await client.post(
        "/register",
        data={
            "email": "leeg@vives.be",
            "username": "leeg",
            "password": "Wachtwoord1!",
        },
    )
    assert response.status_code == 303
    user = (
        await db.execute(select(User).where(User.username == "leeg"))
    ).scalar_one()
    assert isinstance(user.container_password_hash, str)