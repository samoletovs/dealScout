"""One storage contract, every backend — the test that stops "works locally, breaks in Azure".

The SQLite backend runs on a laptop and in these tests; the Table backend runs in the Function
App. Each behaviour the bot relies on is asserted once and run against:

* SQLite;
* the Table backend over an in-memory stand-in for the Azure SDK client (always);
* the Table backend against the Azurite emulator, when one is reachable — start it with
  ``npx azurite-table`` or point ``DEALBOT_TEST_TABLE_CONNECTION`` at one. Skipped otherwise.
"""

from __future__ import annotations

import os
import socket
import uuid
from datetime import timedelta

import pytest
from botfakes import Clock, FakeTableService
from dealbot.profile import Profile
from dealbot.repos import CARDS, LEDGER, PROFILES, member_tables, register_member_table
from dealbot.storage import MAX_DATA_CHARS, SqliteBackend, iso
from dealbot.tablestorage import TableBackend

# The SDK's shorthand for Azurite's well-known development account on 127.0.0.1:10002.
AZURITE = "UseDevelopmentStorage=true"


def _azurite() -> str:
    connection = os.getenv("DEALBOT_TEST_TABLE_CONNECTION", "")
    if connection:
        return connection
    try:
        with socket.create_connection(("127.0.0.1", 10002), timeout=0.2):
            return AZURITE
    except OSError:
        return ""


@pytest.fixture(params=["table-fake", "table-azurite"])
def two_tables(request):
    """Two Table backends over the same tables, like two Function instances."""
    if request.param == "table-fake":
        service = FakeTableService()
        yield TableBackend(service=service), TableBackend(service=service)
        return
    connection = _azurite()
    if not connection:
        pytest.skip("no Azurite endpoint (run `npx azurite-table` or set DEALBOT_TEST_TABLE_CONNECTION)")
    prefix = f"t{uuid.uuid4().hex[:10]}"
    first = TableBackend(connection_string=connection, prefix=prefix)
    yield first, TableBackend(connection_string=connection, prefix=prefix)
    for name in first.table_names():
        first._service.delete_table(name)


def _interleave(backend, between):
    """Run ``between`` after ``backend`` has read a row but before it acts on it."""
    original = backend._read

    def read_then_yield(table, pk, rk):
        entity = original(table, pk, rk)
        between()
        return entity

    backend._read = read_then_yield


@pytest.fixture(params=["sqlite", "table-fake", "table-azurite"])
def backend(request):
    if request.param == "sqlite":
        yield SqliteBackend(":memory:")
        return
    if request.param == "table-fake":
        yield TableBackend(service=FakeTableService())
        return
    connection = _azurite()
    if not connection:
        pytest.skip("no Azurite endpoint (run `npx azurite-table` or set DEALBOT_TEST_TABLE_CONNECTION)")
    real = TableBackend(connection_string=connection, prefix=f"t{uuid.uuid4().hex[:10]}")
    yield real
    for name in real.table_names():
        real._service.delete_table(name)


def test_get_put_round_trip_and_overwrite(backend):
    assert backend.get("tbl", "p", "r") is None

    backend.put("tbl", "p", "r", {"brands": ["Pappus", "Džemperis"], "note": "Шерсть 🧶"})
    backend.put("tbl", "p", "r", {"brands": ["COS"]})

    assert backend.get("tbl", "p", "r") == {"brands": ["COS"]}


def test_insert_only_creates(backend):
    assert backend.insert("tbl", "p", "r", {"n": 1}) is True
    assert backend.insert("tbl", "p", "r", {"n": 2}) is False
    assert backend.get("tbl", "p", "r") == {"n": 1}


def test_take_consumes_exactly_once(backend):
    backend.put("tbl", "codes", "abc", {"by": "1"})

    assert backend.take("tbl", "codes", "abc") == {"by": "1"}
    assert backend.take("tbl", "codes", "abc") is None
    assert backend.get("tbl", "codes", "abc") is None


def test_delete_reports_whether_anything_was_there(backend):
    backend.put("tbl", "p", "r", {})

    assert backend.delete("tbl", "p", "r") is True
    assert backend.delete("tbl", "p", "r") is False


def test_partition_and_scan(backend):
    backend.put("tbl", "a", "2", {"v": 2}, ts="2026-11-02T00:00:00Z")
    backend.put("tbl", "a", "1", {"v": 1}, ts="2026-11-01T00:00:00Z")
    backend.put("tbl", "b", "1", {"v": 3}, ts="2026-11-03T00:00:00Z")

    assert [r.rk for r in backend.partition("tbl", "a")] == ["1", "2"]
    assert len(backend.scan("tbl")) == 3
    assert [r.data["v"] for r in backend.scan("tbl", since="2026-11-02T00:00:00Z")] == [2, 3]


def test_drop_partition_leaves_other_partitions(backend):
    for rk in ("1", "2", "3"):
        backend.put("tbl", "gone", rk, {})
    backend.put("tbl", "kept", "1", {})

    assert backend.drop_partition("tbl", "gone") == 3
    assert backend.partition("tbl", "gone") == []
    assert len(backend.partition("tbl", "kept")) == 1


def test_unsafe_keys_and_oversized_rows_are_refused(backend):
    for key in ("a/b", "a#b", "a?b", "", "x" * 200):
        with pytest.raises(ValueError):
            backend.put("tbl", key, "r", {})
    with pytest.raises(ValueError):
        backend.put("tbl", "p", "r", {"blob": "x" * (MAX_DATA_CHARS + 1)})


def test_two_takes_of_one_row_have_exactly_one_winner(two_tables):
    """One invite link, two taps at once: only one person may get in."""
    slow, fast = two_tables
    slow.put("tbl", "codes", "abc", {"by": "1"})
    won: list = []
    _interleave(slow, lambda: won.append(fast.take("tbl", "codes", "abc")))

    assert slow.take("tbl", "codes", "abc") is None
    assert won == [{"by": "1"}]


def test_a_take_loses_cleanly_to_a_concurrent_writer(two_tables):
    slow, other = two_tables
    slow.put("tbl", "codes", "abc", {"by": "1"})
    _interleave(slow, lambda: other.put("tbl", "codes", "abc", {"by": "2"}))

    assert slow.take("tbl", "codes", "abc") is None
    assert other.get("tbl", "codes", "abc") == {"by": "2"}


# ── the repositories on top ─────────────────────────────────────────
def test_forget_drops_every_member_table_including_ones_registered_later(store):
    store.save_profile("1001", Profile(brands=["COS"]))
    store.record_card("1001", "k1", {"price": 10}, Clock()())
    store.add_ledger("1001", {"verdict": "up", "card_key": "k1"}, Clock()())
    store.save_profile("1002", Profile(brands=["Arket"]))
    register_member_table("dealbottestextra")
    store.backend.put("dealbottestextra", "1001", "x", {"page": "state"})

    store.forget("1001")

    for table in (PROFILES, CARDS, LEDGER, "dealbottestextra"):
        assert store.backend.partition(table, "1001") == []
    assert store.profile("1002").brands == ["Arket"]
    assert "dealbottestextra" in member_tables()


def test_current_verdicts_keep_each_members_latest_tap(store):
    clock = Clock()
    store.add_ledger("1001", {"verdict": "down", "card_key": "k"}, clock())
    clock.advance(minutes=1)
    store.add_ledger("1001", {"verdict": "up", "card_key": "k"}, clock())
    store.add_ledger("1002", {"verdict": "bought", "card_key": "k"}, clock())

    verdicts = store.current_verdicts()

    assert verdicts[("1001", "k")]["verdict"] == "up"
    assert verdicts[("1002", "k")]["verdict"] == "bought"


def test_old_unrated_cards_are_pruned_but_rated_ones_stay(store):
    clock = Clock()
    old = iso(clock() - timedelta(days=100))
    store.record_card("1001", "unrated", {"sent_at": old, "verdict": ""}, clock())
    store.record_card("1001", "rated", {"sent_at": old, "verdict": "up"}, clock())

    removed = store.prune_cards("1001", store.cards("1001"), clock())

    assert removed == 1
    assert set(store.cards("1001")) == {"rated"}


def test_profiles_lists_every_member_for_the_wardrobe_run(store):
    store.save_profile("1001", Profile(brands=["COS"]))
    store.save_profile("1002", Profile(sizes={"dress": "38"}))

    assert {chat: p.to_dict()["brands"] for chat, p in store.profiles()} == {"1001": ["COS"], "1002": []}
