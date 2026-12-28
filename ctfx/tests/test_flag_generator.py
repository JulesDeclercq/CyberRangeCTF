"""Pure-function tests for the flag ladder generator (no database, no event loop).

Kept separate from ``test_flag_ladders.py`` because that module carries a
module-level ``pytest.mark.asyncio``, which pytest-asyncio warns about for any
synchronous test in the same file.
"""
from ctfx.flags import fresh_salt, generate_ladder


def test_ladders_differ_between_teams_and_across_runs():
    """A flag one team finds must not be the answer for another team."""
    a = generate_ladder(1, 7, "salt-a")
    b = generate_ladder(2, 7, "salt-b")
    assert len(a) == len(b) == 10
    assert not set(a) & set(b)
    # Same inputs replay identically (a relaunch must not invalidate progress).
    assert generate_ladder(1, 7, "salt-a") == a
    # Different salt for the same team/challenge yields a different ladder.
    assert generate_ladder(1, 7, "salt-c") != a


def test_flag_values_survive_sed_and_python_source():
    """Init scripts splice flags with `sed`, into source, and as raw bytes."""
    for value in generate_ladder(3, 1, "s"):
        # `/` and `&` would break `sed -i s/.../value/`; quotes and backslashes
        # would break CRY-02's `KEY = b"__F1__"` embedding.
        assert value.startswith("flag{") and value.endswith("}")
        assert all(c.isalnum() or c in "{}" for c in value), value


def test_fresh_salt_is_unpredictable():
    assert len({fresh_salt() for _ in range(50)}) == 50