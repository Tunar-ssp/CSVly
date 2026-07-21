"""Application configuration loaded from environment / .env file."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(BASE_DIR.parent / ".env", BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- General ---
    app_name: str = "DataSöhbət"
    debug: bool = False
    data_dir: Path = BASE_DIR / "data"

    # --- LLM ---
    gemini_keys: str = Field(default="", description="Comma-separated Gemini API keys")
    # Use the rolling "-latest" aliases, not dated snapshots: gemini-2.0-flash
    # (quota 0) and gemini-2.5-flash/-flash-lite (404, pulled for new projects)
    # have both gone dead under us. The aliases stay pointed at a live model.
    # flash-lite is the default: measured 0.5s/call vs flash's erratic 2-40s
    # on the free tier, and its tool calling handles every registry tool.
    gemini_model: str = "gemini-flash-lite-latest"
    gemini_model_fallback: str = "gemini-flash-latest"
    llm_max_output_tokens: int = 4096
    llm_request_timeout_s: float = 60.0
    # race a 2nd key when the 1st streams nothing for this long (0/neg disables)
    llm_hedge_delay_s: float = 5.0
    # "deep" chat mode: stronger model + dynamic thinking for complex asks
    gemini_model_deep: str = "gemini-flash-latest"
    gemini_deep_thinking_budget: int = -1  # -1 = model decides how long to think
    llm_deep_timeout_s: float = 120.0
    # Gemini 2.5 models have dynamic "thinking" ON by default, adding 10s+ of
    # latency per turn (and pushing past the stream timeout). 0 disables it for
    # flash/flash-lite. Note: 2.5-pro cannot disable thinking (min 128).
    gemini_thinking_budget: int = 0
    # Free-tier defaults per key (conservative)
    key_rpm_limit: int = 10
    key_rpd_limit: int = 200
    key_tpm_limit: int = 250_000

    # --- Agent ---
    agent_max_iterations: int = 6
    agent_history_turns: int = 12
    agent_code_repair_attempts: int = 2

    # --- Ingestion ---
    max_upload_bytes: int = 200 * 1024 * 1024
    lazy_scan_threshold_bytes: int = 20 * 1024 * 1024
    profile_top_values: int = 5
    infer_schema_rows: int = 10_000

    # --- Sandbox ---
    sandbox_enabled: bool = True
    # bump the tag when executor_image/ changes — the pool builds missing tags on startup
    sandbox_image: str = "datasohbet-executor:v2"
    sandbox_mem_limit: str = "1g"
    sandbox_cpus: float = 1.0
    sandbox_pids_limit: int = 64
    sandbox_exec_timeout_s: float = 30.0
    sandbox_max_execs_per_container: int = 200
    sandbox_pool_size: int = 2

    # --- Versioning ---
    snapshot_keep_last: int = 5
    snapshot_max_total: int = 20

    @field_validator("data_dir", mode="after")
    @classmethod
    def _ensure_data_dir(cls, v: Path) -> Path:
        v.mkdir(parents=True, exist_ok=True)
        return v

    @property
    def gemini_key_list(self) -> list[str]:
        """Parsed, de-duplicated (order-preserving) key list."""
        seen: set[str] = set()
        keys: list[str] = []
        for raw in self.gemini_keys.split(","):
            k = raw.strip()
            if k and k not in seen:
                seen.add(k)
                keys.append(k)
        return keys


@lru_cache
def get_settings() -> Settings:
    return Settings()
