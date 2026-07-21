import asyncio

import pytest

from app.errors import AllKeysExhaustedError, NoValidKeysError
from app.llm.key_pool import AuthError, KeyPool, RateLimitedError, ServerError
from app.llm.key_state import KeyStatus


def make_pool(n=3, rpm=100, rpd=1000, tpm=100_000):
    return KeyPool([f"key-{i:02d}-abcd" for i in range(n)], rpm, rpd, tpm)


async def test_rotates_to_next_key_on_429():
    pool = make_pool(3)
    used = []

    async def fn(key):
        used.append(key)
        if len(used) < 3:
            raise RateLimitedError()
        return "ok"

    assert await pool.execute(fn) == "ok"
    assert len(set(used)) == 3  # three distinct keys tried


async def test_all_keys_exhausted_raises_with_eta():
    pool = make_pool(2)

    async def fn(key):
        raise RateLimitedError(retry_after_s=30.0)

    with pytest.raises(AllKeysExhaustedError) as exc:
        await pool.execute(fn)
    assert exc.value.retry_after_s > 0


async def test_dead_key_never_reused():
    pool = make_pool(2)
    calls = []

    async def fail_auth(key):
        calls.append(key)
        raise AuthError()

    with pytest.raises(NoValidKeysError):
        await pool.execute(fail_auth)
    dead = [k for k in pool._keys if k.status == KeyStatus.DEAD]
    assert len(dead) == 2

    with pytest.raises(NoValidKeysError):
        await pool.acquire()


async def test_partial_dead_pool_still_reports_exhausted_not_invalid():
    """One DEAD + one rate-limited key: the busy message (with ETA) is correct,
    not the invalid-keys one."""
    pool = make_pool(2)

    async def fn(key):
        if key.endswith("00-abcd"):
            raise AuthError()
        raise RateLimitedError(retry_after_s=30.0)

    with pytest.raises(AllKeysExhaustedError):
        await pool.execute(fn)


async def test_server_error_retries_same_key_then_moves_on():
    pool = make_pool(2)
    attempts = []

    async def fn(key):
        attempts.append(key)
        if len(attempts) <= 3:
            raise ServerError("boom")
        return "ok"

    result = await pool.execute(fn, max_server_retries=2)
    assert result == "ok"
    # first key tried 3x (1 + 2 retries), then second key succeeded
    assert attempts[0] == attempts[1] == attempts[2]
    assert attempts[3] != attempts[0]


async def test_rpm_headroom_blocks_key():
    pool = make_pool(1, rpm=2)
    key = await pool.acquire()
    key.on_success()
    key.on_success()
    with pytest.raises(AllKeysExhaustedError):
        await pool.acquire()


async def test_daily_exhaustion_state():
    pool = make_pool(1)
    key = await pool.acquire()
    key.on_rate_limited(None, daily=True)
    assert key.status == KeyStatus.EXHAUSTED
    assert not key.is_available()


async def test_cooldown_recovers():
    pool = make_pool(1)
    key = await pool.acquire()
    key.on_rate_limited(retry_after_s=0.05)
    assert key.status == KeyStatus.COOLING
    await asyncio.sleep(0.06)
    assert key.is_available()


async def test_lru_spreads_load():
    pool = make_pool(3)
    seen = set()

    async def fn(key):
        seen.add(key)
        return key

    for _ in range(3):
        await pool.execute(fn)
    assert len(seen) == 3


async def test_concurrent_execution_is_safe():
    pool = make_pool(5)

    async def fn(key):
        await asyncio.sleep(0.01)
        return key

    results = await asyncio.gather(*(pool.execute(fn) for _ in range(20)))
    assert len(results) == 20


def test_snapshot_masks_keys():
    pool = make_pool(2)
    snap = pool.snapshot()
    assert snap["total"] == 2
    for entry in snap["keys"]:
        assert "abcd" in entry["key"]
        assert "key-0" not in entry["key"].replace("key#0", "")  # full key never leaks


def test_empty_pool_rejected():
    with pytest.raises(ValueError):
        KeyPool([], 10, 100, 1000)


def test_translate_error_maps_400_invalid_key_to_auth():
    """Gemini rejects bad keys with 400 API_KEY_INVALID, not 401/403."""
    from google.genai import errors as genai_errors

    from app.llm.client import _translate_error

    e = genai_errors.ClientError(
        400,
        {
            "error": {
                "code": 400,
                "message": "API key not valid. Please pass a valid API key.",
                "status": "INVALID_ARGUMENT",
                "details": [{"reason": "API_KEY_INVALID"}],
            }
        },
    )
    assert isinstance(_translate_error(e), AuthError)


def test_translate_error_maps_other_4xx_to_llm_error():
    from google.genai import errors as genai_errors

    from app.errors import LLMError
    from app.llm.client import _translate_error

    e = genai_errors.ClientError(400, {"error": {"code": 400, "message": "Invalid content"}})
    out = _translate_error(e)
    assert isinstance(out, LLMError)
    assert out.params["status"] == 400


def test_parse_response_malformed_function_call_raises_server_error():
    from types import SimpleNamespace

    import pytest as _pytest

    from app.llm.client import GeminiClient

    client = GeminiClient.__new__(GeminiClient)  # no pool needed for parsing
    response = SimpleNamespace(
        candidates=[SimpleNamespace(content=None, finish_reason="MALFORMED_FUNCTION_CALL")],
        prompt_feedback=None,
    )
    with _pytest.raises(ServerError):
        client._parse_response(response)


def test_parse_response_empty_non_stop_turn_raises_server_error():
    from types import SimpleNamespace

    import pytest as _pytest

    from app.llm.client import GeminiClient

    client = GeminiClient.__new__(GeminiClient)
    response = SimpleNamespace(
        candidates=[SimpleNamespace(content=SimpleNamespace(parts=[]), finish_reason="OTHER")],
        prompt_feedback=None,
    )
    with _pytest.raises(ServerError):
        client._parse_response(response)
