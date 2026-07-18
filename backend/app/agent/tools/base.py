"""Tool abstractions for the agent.

Two families:
- MutationTool: deterministic dataset transforms. Never run directly by the
  LLM when destructive — first `preview()` (exact impact), then user confirms,
  then `execute()` producing an event. Must also emit equivalent Polars code
  for the reproducible-script export.
- AnalysisTool: cheap read-only helpers executed in-process (no sandbox).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import polars as pl


class ToolArgError(Exception):
    """Invalid tool arguments; message is fed back to the LLM verbatim."""


@dataclass
class Preview:
    """Exact impact of a mutation, computed by a dry run."""

    summary_key: str  # i18n key, e.g. "confirm.drop_null_rows"
    summary_params: dict[str, Any]
    rows_before: int
    rows_after: int
    cols_before: int
    cols_after: int

    @property
    def rows_removed(self) -> int:
        return self.rows_before - self.rows_after

    def to_payload(self) -> dict[str, Any]:
        pct = round(100 * self.rows_removed / self.rows_before, 1) if self.rows_before else 0.0
        return {
            "summary_key": self.summary_key,
            "summary_params": {**self.summary_params, "pct": pct},
            "rows_before": self.rows_before,
            "rows_after": self.rows_after,
            "cols_before": self.cols_before,
            "cols_after": self.cols_after,
        }


@dataclass
class AnalysisResult:
    """Result of a cheap analysis tool: data for the LLM + optional chart."""

    data: Any
    chart: dict[str, Any] | None = None
    meta: dict[str, Any] = field(default_factory=dict)


def require_column(df: pl.DataFrame, column: str) -> None:
    if column not in df.columns:
        close = [c for c in df.columns if c.lower() == column.lower()]
        hint = f" Did you mean {close[0]!r}?" if close else f" Available: {df.columns}"
        raise ToolArgError(f"Column {column!r} does not exist.{hint}")


def require_columns(df: pl.DataFrame, columns: list[str]) -> None:
    for c in columns:
        require_column(df, c)


class BaseTool(ABC):
    name: str
    description: str

    @abstractmethod
    def schema(self) -> dict[str, Any]:
        """Gemini function-declaration parameter schema (OpenAPI subset)."""


class MutationTool(BaseTool):
    destructive: bool = True
    summary_key: str  # i18n key describing the applied event

    @abstractmethod
    def validate(self, df: pl.DataFrame, args: dict[str, Any]) -> dict[str, Any]:
        """Validate/normalize args against the current frame. Raises ToolArgError."""

    @abstractmethod
    def execute(self, df: pl.DataFrame, args: dict[str, Any]) -> pl.DataFrame:
        """Pure transform. Args are pre-validated."""

    @abstractmethod
    def to_polars_code(self, args: dict[str, Any]) -> str:
        """Equivalent standalone Polars statement(s) operating on `df`."""

    def preview(self, df: pl.DataFrame, args: dict[str, Any]) -> Preview:
        """Default preview: run execute() on the frame and diff shapes.
        Frames here are session-scale, so a dry run is affordable and exact."""
        result = self.execute(df, args)
        return Preview(
            summary_key=f"confirm.{self.name}",
            summary_params=self.summary_params_for(df, result, args),
            rows_before=df.height,
            rows_after=result.height,
            cols_before=df.width,
            cols_after=result.width,
        )

    def summary_params_for(
        self, before: pl.DataFrame, after: pl.DataFrame, args: dict[str, Any]
    ) -> dict[str, Any]:
        return {"rows_removed": before.height - after.height, **_str_args(args)}


class AnalysisTool(BaseTool):
    @abstractmethod
    def run(self, df: pl.DataFrame, args: dict[str, Any]) -> AnalysisResult: ...


def _str_args(args: dict[str, Any]) -> dict[str, Any]:
    return {k: (", ".join(v) if isinstance(v, list) else v) for k, v in args.items()}
