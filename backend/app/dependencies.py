"""Application service container and FastAPI dependency providers."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import polars as pl

from app.agent.confirmation import ConfirmationStore
from app.agent.orchestrator import AgentOrchestrator
from app.agent.tools.registry import ToolRegistry
from app.config import Settings
from app.errors import NoDataUploadedError
from app.ingestion.models import DataProfile, FileMeta
from app.ingestion.profiler import build_profile
from app.llm.client import GeminiClient
from app.llm.key_pool import KeyPool
from app.sandbox.manager import ExecutorPool
from app.sessions.db import Database
from app.sessions.files import SessionFiles
from app.sessions.models import Session
from app.sessions.store import MessageStore, SessionStore
from app.streaming.bus import EventBus
from app.versioning.event_store import EventStore
from app.versioning.version_manager import VersionManager

log = logging.getLogger(__name__)


class ProfileService:
    """Profiles the *current* version of a session's data, cached per version."""

    def __init__(self, vm: VersionManager, settings: Settings):
        self._vm = vm
        self._settings = settings
        self._cache: dict[tuple[str, int], DataProfile] = {}

    def meta_path(self, session_id: str):
        return SessionFiles(self._settings.data_dir, session_id).root / "meta.json"

    def save_meta(self, session_id: str, meta: FileMeta) -> None:
        self.meta_path(session_id).write_text(meta.model_dump_json())

    def load_meta(self, session_id: str) -> FileMeta:
        path = self.meta_path(session_id)
        if not path.exists():
            raise NoDataUploadedError()
        return FileMeta.model_validate_json(path.read_text())

    def get(self, session: Session, df: pl.DataFrame | None = None) -> DataProfile:
        if not session.has_data:
            raise NoDataUploadedError()
        key = (session.id, session.current_version)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        if df is None:
            df = self._vm.load_version(session)
        profile = build_profile(df, self.load_meta(session.id))
        if len(self._cache) > 64:
            self._cache.clear()
        self._cache[key] = profile
        return profile

    def put(self, session_id: str, version: int, profile: DataProfile) -> None:
        self._cache[(session_id, version)] = profile


@dataclass
class AppServices:
    settings: Settings
    db: Database
    sessions: SessionStore
    messages: MessageStore
    events: EventStore
    registry: ToolRegistry
    version_manager: VersionManager
    profiles: ProfileService
    bus: EventBus
    confirmations: ConfirmationStore
    key_pool: KeyPool | None = None
    llm: GeminiClient | None = None
    llm_deep: GeminiClient | None = None
    sandbox: ExecutorPool | None = None
    orchestrator: AgentOrchestrator | None = None
    suggestion_cache: dict[tuple[str, int], list[str]] = field(default_factory=dict)

    @property
    def llm_ready(self) -> bool:
        return self.orchestrator is not None


def build_services(settings: Settings) -> AppServices:
    db = Database(settings.data_dir / "app.sqlite3")
    sessions = SessionStore(db)
    messages = MessageStore(db)
    events = EventStore(db)
    registry = ToolRegistry(include_run_code=settings.sandbox_enabled)
    vm = VersionManager(
        sessions,
        events,
        registry,
        settings.data_dir,
        snapshot_keep_last=settings.snapshot_keep_last,
        snapshot_max_total=settings.snapshot_max_total,
    )
    services = AppServices(
        settings=settings,
        db=db,
        sessions=sessions,
        messages=messages,
        events=events,
        registry=registry,
        version_manager=vm,
        profiles=ProfileService(vm, settings),
        bus=EventBus(),
        confirmations=ConfirmationStore(),
    )

    keys = settings.gemini_key_list
    if keys:
        services.key_pool = KeyPool(
            keys, settings.key_rpm_limit, settings.key_rpd_limit, settings.key_tpm_limit
        )
        services.llm = GeminiClient(
            services.key_pool,
            settings.gemini_model,
            settings.llm_max_output_tokens,
            settings.llm_request_timeout_s,
            thinking_budget=settings.gemini_thinking_budget,
            hedge_delay_s=settings.llm_hedge_delay_s if settings.llm_hedge_delay_s > 0 else None,
        )
        services.llm_deep = GeminiClient(
            services.key_pool,
            settings.gemini_model_deep,
            settings.llm_max_output_tokens,
            settings.llm_deep_timeout_s,
            thinking_budget=settings.gemini_deep_thinking_budget,
            hedge_delay_s=None,  # deep mode is allowed to be slow; don't burn keys
        )
    else:
        log.warning("no GEMINI_KEYS configured — chat is disabled, upload/profiling still works")

    if settings.sandbox_enabled:
        services.sandbox = ExecutorPool(
            settings.sandbox_image,
            settings.data_dir,
            pool_size=settings.sandbox_pool_size,
            mem_limit=settings.sandbox_mem_limit,
            cpus=settings.sandbox_cpus,
            pids_limit=settings.sandbox_pids_limit,
            exec_timeout_s=settings.sandbox_exec_timeout_s,
            max_execs=settings.sandbox_max_execs_per_container,
        )

    if services.llm is not None:
        services.orchestrator = AgentOrchestrator(
            services.llm,
            registry,
            vm,
            messages,
            services.confirmations,
            services.bus,
            services.sandbox,
            services.profiles,
            max_iterations=settings.agent_max_iterations,
            history_turns=settings.agent_history_turns,
            code_repair_attempts=settings.agent_code_repair_attempts,
            llm_deep=services.llm_deep,
        )
    return services


_HOLDER: dict = {}


def set_services(services: AppServices) -> None:
    _HOLDER["services"] = services


def get_services() -> AppServices:
    services = _HOLDER.get("services")
    assert services is not None, "services not initialized"
    return services
