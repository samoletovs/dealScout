"""Who gets in: closed by default, admins from settings, one-time links and claim tickets."""

from __future__ import annotations

from datetime import timedelta

from botfakes import run, text
from conftest import OWNER, STRANGER, WIFE
from dealbot.bot import Bot
from dealbot.profile import Profile
from dealbot.settings import Settings


def _link_code(telegram) -> str:
    link = next(m["text"] for m in telegram.messages if "t.me/" in m["text"])
    return link.split("start=")[1].split()[0]


def test_with_no_admins_configured_nobody_gets_in(store, telegram, clock):
    closed = Bot(store, telegram, Settings(bot_token="x"), now=clock)

    assert run(closed.handle_update(text(OWNER, "/start"))) == "stranger"
    assert store.members() == []


def test_a_stranger_learns_only_their_own_number_and_nothing_is_stored(bot, store, telegram):
    action = run(bot.handle_update(text(STRANGER, "hello", language="ru")))

    assert action == "stranger"
    assert STRANGER in telegram.last(STRANGER) and "частный" in telegram.last(STRANGER)
    assert store.member(STRANGER) is None and store.profile(STRANGER) is None


def test_the_admin_is_admitted_and_welcomed_in_their_telegram_language(bot, store, telegram):
    run(bot.handle_update(text(OWNER, "/start", language="lv")))

    assert store.member(OWNER).via == "admin"
    assert "Sveiki" in telegram.last(OWNER)


def test_an_invite_link_admits_one_person_exactly_once(bot, store, telegram):
    run(bot.handle_update(text(OWNER, "/invite")))
    code = _link_code(telegram)

    assert run(bot.handle_update(text(WIFE, f"/start {code}", language="lv"))) == "welcome"
    assert run(bot.handle_update(text(STRANGER, f"/start {code}"))) == "stranger"
    assert store.member(WIFE).via == "link" and store.member(WIFE).by == OWNER
    assert "expired or was already used" in telegram.last(STRANGER)


def test_an_invite_link_expires_after_48_hours(bot, telegram, clock):
    run(bot.handle_update(text(OWNER, "/invite")))
    code = _link_code(telegram)
    clock.advance(hours=48, seconds=1)

    assert run(bot.handle_update(text(WIFE, f"/start {code}"))) == "stranger"


def test_only_the_code_hash_is_stored(bot, store, telegram):
    run(bot.handle_update(text(OWNER, "/invite")))
    code = _link_code(telegram)

    stored = [row.rk for row in store.backend.partition("dealbotaccess", "codes")]
    assert code not in stored and len(stored) == 1 and len(stored[0]) == 64


def test_a_handle_invite_is_claimed_by_the_first_chat_and_then_consumed(bot, store, telegram):
    run(bot.handle_update(text(OWNER, "/invite @Wife_Handle")))

    assert run(bot.handle_update(text(WIFE, "hi", username="wife_handle"))) != "stranger"
    assert "Hi! I'm dealScout" in telegram.texts(WIFE)[0]
    assert store.member(WIFE).via == "handle"
    assert store.invites() == {}
    assert run(bot.handle_update(text(STRANGER, "hi", username="wife_handle"))) == "stranger"


def test_an_id_invite_works_for_someone_without_a_username(bot, store):
    run(bot.handle_update(text(OWNER, f"/invite {WIFE}")))

    assert run(bot.handle_update(text(WIFE, "/start"))) == "welcome"
    assert store.member(WIFE).via == "id"


def test_an_admin_handle_is_pinned_to_the_first_chat_that_uses_it(store, telegram, clock):
    bot = Bot(store, telegram, Settings(bot_token="x", admins=("owner_handle",)), now=clock)
    run(bot.handle_update(text(OWNER, "/start", username="owner_handle")))

    assert run(bot.handle_update(text(STRANGER, "/users", username="owner_handle"))) == "stranger"
    run(bot.handle_update(text(OWNER, "/users", username="owner_handle")))
    assert "👑" in telegram.last(OWNER)


def test_revoking_a_member_removes_access_and_deletes_their_data(bot, store, telegram):
    run(bot.handle_update(text(OWNER, f"/invite {WIFE}")))
    run(bot.handle_update(text(WIFE, "add COS")))

    run(bot.handle_update(text(OWNER, f"/revoke {WIFE}")))

    assert store.member(WIFE) is None and store.profile(WIFE) is None
    assert run(bot.handle_update(text(WIFE, "hello"))) == "stranger"


def test_admins_cannot_be_revoked_from_chat_and_members_cannot_administer(bot, store, telegram):
    run(bot.handle_update(text(OWNER, f"/invite {WIFE}")))
    run(bot.handle_update(text(WIFE, "/start")))

    run(bot.handle_update(text(OWNER, f"/revoke {OWNER}")))
    assert "can't be removed" in telegram.last(OWNER)
    for command in ("/invite", "/users", f"/revoke {OWNER}", "/invite @someone_else"):
        run(bot.handle_update(text(WIFE, command)))
        assert telegram.last(WIFE) == "Only an admin can do that."
    assert store.member(OWNER) is not None


def test_users_lists_ids_and_how_they_joined_but_no_names(bot, store, telegram):
    run(bot.handle_update(text(OWNER, "/start", username="owner_name")))
    run(bot.handle_update(text(OWNER, f"/invite {WIFE}")))
    run(bot.handle_update(text(WIFE, "/start", username="wife_name")))
    run(bot.handle_update(text(OWNER, "/invite @pending_person")))

    run(bot.handle_update(text(OWNER, "/users")))
    listing = telegram.last(OWNER)

    assert OWNER in listing and WIFE in listing and "@pending_person" in listing
    assert "owner_name" not in listing and "wife_name" not in listing


def test_forget_keeps_access_so_no_new_invite_is_needed(bot, store, telegram, clock):
    run(bot.handle_update(text(OWNER, "add COS")))
    store.save_profile(OWNER, Profile(brands=["COS"]))

    store.forget(OWNER)
    clock.advance(days=1)

    assert run(bot.handle_update(text(OWNER, "hello"))) != "stranger"
    assert store.member(OWNER) is not None


def test_a_stale_invite_ticket_does_not_outlive_its_member(bot, store):
    run(bot.handle_update(text(OWNER, f"/invite {WIFE}")))
    run(bot.handle_update(text(WIFE, "hi", username="wife_handle")))

    assert store.invites() == {}
    assert store.active_codes(bot._now() + timedelta(days=1)) == 0


def test_an_admin_handle_is_pinned_even_when_its_owner_was_already_a_member(store, telegram, clock):
    """The wife joins by link, is later made admin by @handle, then renames herself. Whoever
    registers her old username must not become admin, nor be able to revoke her."""
    owner_only = Bot(store, telegram, Settings(bot_token="x", admins=(OWNER,)), now=clock)
    run(owner_only.handle_update(text(OWNER, "/invite")))
    run(owner_only.handle_update(text(WIFE, f"/start {_link_code(telegram)}", username="wife_h")))
    both = Bot(store, telegram, Settings(bot_token="x", admins=(OWNER, "wife_h")), now=clock)

    run(both.handle_update(text(WIFE, "/users", username="wife_h")))
    assert "👑" in telegram.last(WIFE)
    assert run(both.handle_update(text(STRANGER, "/users", username="wife_h"))) == "stranger"
    run(both.handle_update(text(OWNER, f"/revoke {WIFE}")))
    assert store.member(WIFE) is not None and "can't be removed" in telegram.last(OWNER)


def test_joining_by_link_drops_invites_left_for_the_same_person_so_revoke_holds(bot, store, telegram):
    run(bot.handle_update(text(OWNER, "/invite @alice_k")))
    run(bot.handle_update(text(OWNER, "/invite")))
    run(bot.handle_update(text(WIFE, f"/start {_link_code(telegram)}", username="alice_k")))

    assert store.invites() == {}
    run(bot.handle_update(text(OWNER, f"/revoke {WIFE}")))
    assert run(bot.handle_update(text(WIFE, "hello", username="alice_k"))) == "stranger"


def test_revoking_by_handle_says_members_are_removed_by_number(bot, store, telegram):
    run(bot.handle_update(text(OWNER, "/invite @alice_k")))
    run(bot.handle_update(text(WIFE, "hi", username="alice_k")))

    run(bot.handle_update(text(OWNER, "/revoke @alice_k")))

    assert "/users" in telegram.last(OWNER) and "by number" in telegram.last(OWNER)
    assert store.member(WIFE) is not None


def test_revoking_a_member_warns_about_invites_still_pending(bot, store, telegram):
    run(bot.handle_update(text(OWNER, f"/invite {WIFE}")))
    run(bot.handle_update(text(WIFE, "hi")))
    run(bot.handle_update(text(OWNER, "/invite @maybe_her")))

    run(bot.handle_update(text(OWNER, f"/revoke {WIFE}")))

    assert "Invites still pending: @maybe_her" in telegram.last(OWNER)


def test_a_revoke_also_cancels_unused_invite_links_and_says_so(bot, store, telegram):
    """A one-time link is not tied to a person, so an unused one would let a revoked member back in."""
    run(bot.handle_update(text(OWNER, "/invite")))
    code = _link_code(telegram)
    run(bot.handle_update(text(OWNER, "/invite @alice_k")))
    run(bot.handle_update(text(WIFE, "hello", username="alice_k")))

    run(bot.handle_update(text(OWNER, f"/revoke {WIFE}")))

    assert "Also cancelled 1 unused invite link" in telegram.last(OWNER)
    assert run(bot.handle_update(text(WIFE, f"/start {code}", username="alice_k"))) == "stranger"


def test_invite_cancel_drops_unused_links_but_at_cancel_is_still_a_username(bot, store, telegram):
    run(bot.handle_update(text(OWNER, "/invite")))
    code = _link_code(telegram)

    run(bot.handle_update(text(OWNER, "/invite cancel")))
    assert telegram.last(OWNER) == "🔗 Cancelled 1 unused invite link(s)."
    run(bot.handle_update(text(OWNER, "/invite cancel")))
    assert telegram.last(OWNER) == "🔗 There are no unused invite links."
    assert run(bot.handle_update(text(WIFE, f"/start {code}"))) == "stranger"
    run(bot.handle_update(text(OWNER, "/invite @cancel")))
    assert "cancel" in store.invites()
