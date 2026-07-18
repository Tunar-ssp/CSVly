"""ExecutorPool: warm sandbox containers with health checks and recycling."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import httpx

from app.errors import SandboxError, SandboxTimeoutError, SandboxUnavailableError
from app.sandbox import docker_ctl
from app.sandbox.client import ExecutorClient
from app.sandbox.protocol import ExecRequest, ExecResult

log = logging.getLogger(__name__)

STARTUP_HEALTH_ATTEMPTS = 20
STARTUP_HEALTH_DELAY_S = 0.5


class _Executor:
    def __init__(self, container, client: ExecutorClient):
        self.container = container
        self.client = client
        self.exec_count = 0
        self.lock = asyncio.Lock()  # one exec at a time per container


class ExecutorPool:
    """Manages N warm executor containers. Degrades gracefully when Docker is
    missing: `available` turns False and the codegen tool is removed."""

    def __init__(
        self,
        image: str,
        data_dir: Path,
        *,
        pool_size: int = 1,
        mem_limit: str = "1g",
        cpus: float = 1.0,
        pids_limit: int = 64,
        exec_timeout_s: float = 15.0,
        max_execs: int = 200,
    ):
        self._image = image
        self._data_dir = data_dir
        self._pool_size = pool_size
        self._mem_limit = mem_limit
        self._cpus = cpus
        self._pids_limit = pids_limit
        self._timeout = exec_timeout_s
        self._max_execs = max_execs
        self._docker = None
        self._executors: list[_Executor] = []
        self._rr = 0
        self.available = False

    # ---------- lifecycle ----------

    async def start(self) -> None:
        self._docker = docker_ctl.get_docker_client()
        if self._docker is None:
            log.warning("sandbox disabled: Docker daemon not reachable")
            return
        try:
            if not docker_ctl.image_exists(self._docker, self._image):
                context = Path(__file__).parent / "executor_image"
                await asyncio.to_thread(docker_ctl.build_image, self._docker, self._image, context)
            docker_ctl.remove_stale_containers(self._docker)
            for _ in range(self._pool_size):
                self._executors.append(await self._spawn())
            self.available = True
            log.info("sandbox ready: %d executor(s)", len(self._executors))
        except Exception as e:
            log.error("sandbox startup failed: %s", e)
            await self.stop()

    async def _spawn(self) -> _Executor:
        container, base_url = await asyncio.to_thread(
            docker_ctl.start_executor,
            self._docker,
            self._image,
            self._data_dir,
            mem_limit=self._mem_limit,
            cpus=self._cpus,
            pids_limit=self._pids_limit,
        )
        client = ExecutorClient(base_url)
        for _ in range(STARTUP_HEALTH_ATTEMPTS):
            if await client.health():
                return _Executor(container, client)
            await asyncio.sleep(STARTUP_HEALTH_DELAY_S)
        docker_ctl.stop_executor(container)
        raise SandboxError(params={"reason": "executor failed health check"})

    async def stop(self) -> None:
        for ex in self._executors:
            await asyncio.to_thread(docker_ctl.stop_executor, ex.container)
        self._executors.clear()
        self.available = False

    async def _recycle(self, ex: _Executor) -> None:
        log.info("recycling executor %s", getattr(ex.container, "short_id", "?"))
        await asyncio.to_thread(docker_ctl.stop_executor, ex.container)
        try:
            fresh = await self._spawn()
            idx = self._executors.index(ex)
            self._executors[idx] = fresh
        except Exception as e:
            log.error("executor respawn failed: %s", e)
            self._executors.remove(ex)
            if not self._executors:
                self.available = False

    # ---------- execution ----------

    def container_df_path(self, session_id: str, version: int) -> str:
        return f"/data/{session_id}/v{version}.parquet"

    async def execute(self, code: str, session_id: str, version: int) -> ExecResult:
        if not self.available or not self._executors:
            raise SandboxUnavailableError()
        ex = self._executors[self._rr % len(self._executors)]
        self._rr += 1
        request = ExecRequest(
            code=code,
            df_path=self.container_df_path(session_id, version),
            timeout_s=self._timeout,
        )
        async with ex.lock:
            try:
                result = await ex.client.execute(request)
            except httpx.HTTPError as e:
                # container crashed (OOM etc.) — recycle and retry once
                log.warning("executor call failed (%s); recycling and retrying", e)
                await self._recycle(ex)
                if not self.available or not self._executors:
                    raise SandboxUnavailableError() from e
                retry_ex = self._executors[0]
                async with retry_ex.lock:
                    try:
                        result = await retry_ex.client.execute(request)
                    except httpx.HTTPError as e2:
                        raise SandboxError(params={"reason": str(e2)[:200]}) from e2
                    retry_ex.exec_count += 1
            else:
                ex.exec_count += 1

        if result.timed_out:
            # a timeout may leave the container loaded with zombie work — recycle
            asyncio.get_running_loop().create_task(self._recycle(ex))
            raise SandboxTimeoutError(params={"timeout_s": self._timeout})
        if ex.exec_count >= self._max_execs:
            asyncio.get_running_loop().create_task(self._recycle(ex))
        return result

    def snapshot(self) -> dict:
        return {
            "available": self.available,
            "executors": [
                {"id": getattr(ex.container, "short_id", "?"), "execs": ex.exec_count}
                for ex in self._executors
            ],
        }
