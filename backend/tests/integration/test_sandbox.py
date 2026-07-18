"""Sandbox tests — require a running Docker daemon (marked `docker`)."""

import polars as pl
import pytest

from app.errors import SandboxTimeoutError
from app.sandbox.manager import ExecutorPool

pytestmark = pytest.mark.docker


@pytest.fixture(scope="module")
def data_dir(tmp_path_factory):
    root = tmp_path_factory.mktemp("data")
    session_dir = root / "sess1"
    session_dir.mkdir()
    pl.DataFrame({"a": [1, 2, 3], "b": ["x", "y", "z"]}).write_parquet(session_dir / "v0.parquet")
    return root


@pytest.fixture(scope="module")
async def pool(data_dir):
    p = ExecutorPool("datasohbet-executor:latest", data_dir, exec_timeout_s=6.0)
    await p.start()
    if not p.available:
        pytest.skip("Docker not available or image build failed")
    yield p
    await p.stop()


async def test_basic_execution(pool):
    result = await pool.execute("result = {'sum': int(df['a'].sum())}", "sess1", 0)
    assert result.ok
    assert result.result == {"sum": 6}


async def test_chart_output(pool):
    code = (
        "counts = df.group_by('b').len()\n"
        "chart = {'type': 'bar', 'title': 't', 'x': counts['b'].to_list(),"
        " 'series': [{'name': 'n', 'data': counts['len'].to_list()}]}\n"
        "result = {'ok': True}"
    )
    result = await pool.execute(code, "sess1", 0)
    assert result.ok
    assert result.chart["type"] == "bar"


async def test_runtime_error_reported(pool):
    result = await pool.execute("result = df['missing_column'].sum()", "sess1", 0)
    assert not result.ok
    assert "missing_column" in (result.error or "")


async def test_infinite_loop_killed(pool):
    with pytest.raises(SandboxTimeoutError):
        await pool.execute("while True: pass", "sess1", 0)
    # pool recovers for the next call
    result = await pool.execute("result = {'alive': True}", "sess1", 0)
    assert result.ok


async def test_no_network(pool):
    code = (
        "import urllib.request\n"
        "try:\n"
        "    urllib.request.urlopen('http://example.com', timeout=3)\n"
        "    result = {'network': True}\n"
        "except Exception as e:\n"
        "    result = {'network': False}\n"
    )
    result = await pool.execute(code, "sess1", 0)
    assert result.ok
    assert result.result == {"network": False}


async def test_data_mount_read_only(pool):
    code = (
        "try:\n"
        "    open('/data/sess1/hack.txt', 'w')\n"
        "    result = {'wrote': True}\n"
        "except OSError:\n"
        "    result = {'wrote': False}\n"
    )
    result = await pool.execute(code, "sess1", 0)
    assert result.ok
    assert result.result == {"wrote": False}


async def test_memory_bomb_contained(pool):
    result = await pool.execute("x = 'a' * (2 * 1024**3)\nresult = {'len': len(x)}", "sess1", 0)
    assert not result.ok  # MemoryError inside the subprocess, container survives
    follow_up = await pool.execute("result = {'alive': True}", "sess1", 0)
    assert follow_up.ok
