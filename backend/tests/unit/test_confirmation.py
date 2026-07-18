import pytest

from app.agent.confirmation import ConfirmationStore, PendingAction
from app.errors import ActionNotFoundError, StaleActionError


def make_action(session_id="s1", version=0):
    return PendingAction(
        session_id=session_id,
        tool="drop_null_rows",
        args={},
        preview_payload={"rows_before": 10, "rows_after": 7},
        base_version=version,
    )


def test_consume_is_atomic():
    store = ConfirmationStore()
    action = store.put(make_action())
    assert store.consume("s1", action.id, 0).id == action.id
    with pytest.raises(ActionNotFoundError):  # double-confirm
        store.consume("s1", action.id, 0)


def test_stale_when_version_moved():
    store = ConfirmationStore()
    action = store.put(make_action(version=0))
    with pytest.raises(StaleActionError):
        store.consume("s1", action.id, 2)


def test_foreign_session_rejected():
    store = ConfirmationStore()
    action = store.put(make_action(session_id="s1"))
    with pytest.raises(ActionNotFoundError):
        store.consume("other", action.id, 0)


def test_cancel_all():
    store = ConfirmationStore()
    store.put(make_action())
    store.put(make_action())
    assert store.cancel_all("s1") == 2
    assert store.cancel_all("s1") == 0


def test_expired_action_rejected(monkeypatch):
    store = ConfirmationStore()
    action = store.put(make_action())
    monkeypatch.setattr("app.agent.confirmation.ACTION_TTL_S", -1)
    with pytest.raises(ActionNotFoundError):
        store.consume("s1", action.id, 0)
