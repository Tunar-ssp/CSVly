"""Docker container lifecycle for the executor.

Isolation model:
- The container joins a dedicated *internal* bridge network: the host can reach
  the container's IP (the bridge lives on the host), but the container has no
  route to the outside world (no NAT/masquerade on internal networks).
- read-only rootfs, tmpfs /work, session data mounted read-only at /data,
  memory/CPU/pids limits, all capabilities dropped.
"""

from __future__ import annotations

import contextlib
import logging
from pathlib import Path

import docker
from docker.errors import DockerException, ImageNotFound, NotFound

log = logging.getLogger(__name__)

CONTAINER_PORT = 8800
LABEL = "datasohbet-executor"
NETWORK_NAME = "datasohbet-sandbox"


def get_docker_client() -> docker.DockerClient | None:
    try:
        client = docker.from_env()
        client.ping()
        return client
    except (DockerException, Exception) as e:
        log.warning("Docker unavailable: %s", e)
        return None


def image_exists(client: docker.DockerClient, image: str) -> bool:
    try:
        client.images.get(image)
        return True
    except ImageNotFound:
        return False


def build_image(client: docker.DockerClient, image: str, context_dir: Path) -> None:
    log.info("building executor image %s ...", image)
    client.images.build(path=str(context_dir), tag=image, rm=True)


def ensure_internal_network(client: docker.DockerClient):
    try:
        return client.networks.get(NETWORK_NAME)
    except NotFound:
        log.info("creating internal sandbox network %s", NETWORK_NAME)
        return client.networks.create(NETWORK_NAME, driver="bridge", internal=True)


def remove_stale_containers(client: docker.DockerClient) -> None:
    for c in client.containers.list(all=True, filters={"label": LABEL}):
        try:
            log.info("removing stale executor %s", c.short_id)
            c.remove(force=True)
        except NotFound:
            pass


def start_executor(
    client: docker.DockerClient,
    image: str,
    data_dir: Path,
    *,
    mem_limit: str = "1g",
    cpus: float = 1.0,
    pids_limit: int = 64,
) -> tuple[object, str]:
    """Start one executor container; returns (container, base_url)."""
    ensure_internal_network(client)
    container = client.containers.run(
        image,
        detach=True,
        network=NETWORK_NAME,
        mem_limit=mem_limit,
        nano_cpus=int(cpus * 1e9),
        pids_limit=pids_limit,
        read_only=True,
        tmpfs={"/work": "size=256m,mode=1777", "/tmp": "size=64m,mode=1777"},
        volumes={str(data_dir.resolve()): {"bind": "/data", "mode": "ro"}},
        labels={LABEL: "1"},
        security_opt=["no-new-privileges"],
        cap_drop=["ALL"],
    )
    container.reload()
    networks = container.attrs["NetworkSettings"]["Networks"]
    ip = networks[NETWORK_NAME]["IPAddress"]
    if not ip:
        container.remove(force=True)
        raise DockerException("executor container did not receive an IP address")
    return container, f"http://{ip}:{CONTAINER_PORT}"


def stop_executor(container) -> None:
    with contextlib.suppress(NotFound, DockerException):
        container.remove(force=True)
