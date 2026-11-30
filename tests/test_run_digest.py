"""The digest entrypoint must fail, not pass quietly, when it cannot read the mailbox."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from dealscout import run_digest


def test_digest_without_a_mailbox_fails_instead_of_passing(monkeypatch, tmp_path):
    """This ran every three days for months, read nothing, and reported success."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DEALSCOUT_IMAP_USER", raising=False)
    monkeypatch.delenv("DEALSCOUT_IMAP_PASS", raising=False)
    monkeypatch.setattr(run_digest, "load_config", lambda _path: {})
    send = AsyncMock()
    monkeypatch.setattr(run_digest, "send_email", send)

    with pytest.raises(SystemExit) as stopped:
        run_digest.main()

    assert stopped.value.code not in (None, 0)
    assert "mailbox" in str(stopped.value.code)
    send.assert_not_called()
    assert not (tmp_path / "out" / "digest.md").exists()
