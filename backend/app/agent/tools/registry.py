"""ToolRegistry: single source of truth for what the agent can do.

Exports Gemini function declarations, dispatches calls, and implements the
MutationApplier / CodeEmitter protocols used by versioning.
"""

from __future__ import annotations

from typing import Any

import polars as pl

from app.agent.tools.analysis import ALL_ANALYSIS
from app.agent.tools.base import AnalysisTool, MutationTool, ToolArgError
from app.agent.tools.forecasting import ForecastTrend
from app.agent.tools.mutations import ALL_MUTATIONS
from app.agent.tools.mutations_extra import EXTRA_MUTATIONS
from app.agent.tools.statistics import ALL_STATISTICS, STATISTICS_MUTATIONS

RUN_CODE_TOOL_NAME = "run_analysis_code"
REVERT_TOOL_NAME = "revert_to_version"

_REVERT_DECLARATION = {
    "name": REVERT_TOOL_NAME,
    "description": (
        "Restore the dataset to an earlier version. v0 is always the original upload; "
        "no history is lost (a new version is created whose data equals the target's). "
        "Use when the user wants the original/full data back or an earlier state."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "target_version": {
                "type": "integer",
                "description": "Version number to restore (see VERSION HISTORY; 0 = original upload)",
            }
        },
        "required": ["target_version"],
    },
}

_RUN_CODE_DECLARATION = {
    "name": RUN_CODE_TOOL_NAME,
    "description": (
        "Execute Python code against the dataset for open-ended analysis that the "
        "other tools cannot express. The code receives the current data as `df` "
        "(a polars.DataFrame); numpy, scikit-learn and statsmodels are importable for "
        "custom modeling (regression, clustering, feature importance, decomposition). "
        "Assign your findings to a dict named `result`. "
        "To show a chart, assign a dict named `chart` with keys: type ('bar'|'line'|'area'|"
        "'scatter'|'pie'), title, x (list of labels), series (list of {name, data}). "
        "The code CANNOT modify the stored dataset — use the mutation tools for that."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "code": {"type": "string", "description": "Python code using polars as pl and df"},
            "purpose": {"type": "string", "description": "One sentence: what this computes"},
        },
        "required": ["code"],
    },
}


class ToolRegistry:
    def __init__(self, include_run_code: bool = True):
        self.mutations: dict[str, MutationTool] = {
            t.name: t for t in [*ALL_MUTATIONS, *EXTRA_MUTATIONS, *STATISTICS_MUTATIONS]
        }
        self.analysis: dict[str, AnalysisTool] = {
            t.name: t for t in [*ALL_ANALYSIS, ForecastTrend(), *ALL_STATISTICS]
        }
        self.include_run_code = include_run_code

    # ---------- schemas for Gemini ----------

    def declarations(self) -> list[dict[str, Any]]:
        decls: list[dict[str, Any]] = []
        for tool in [*self.mutations.values(), *self.analysis.values()]:
            decls.append(
                {"name": tool.name, "description": tool.description, "parameters": tool.schema()}
            )
        if self.include_run_code:
            decls.append(_RUN_CODE_DECLARATION)
        decls.append(_REVERT_DECLARATION)
        return decls

    # ---------- lookups ----------

    def is_mutation(self, name: str) -> bool:
        return name in self.mutations

    def is_analysis(self, name: str) -> bool:
        return name in self.analysis

    def is_run_code(self, name: str) -> bool:
        return self.include_run_code and name == RUN_CODE_TOOL_NAME

    def is_revert(self, name: str) -> bool:
        return name == REVERT_TOOL_NAME

    def get_mutation(self, name: str) -> MutationTool:
        tool = self.mutations.get(name)
        if tool is None:
            raise ToolArgError(f"Unknown mutation tool {name!r}.")
        return tool

    def get_analysis(self, name: str) -> AnalysisTool:
        tool = self.analysis.get(name)
        if tool is None:
            raise ToolArgError(f"Unknown analysis tool {name!r}.")
        return tool

    # ---------- MutationApplier protocol (used by VersionManager/replay) ----------

    def apply_mutation(self, tool: str, args: dict[str, Any], df: pl.DataFrame) -> pl.DataFrame:
        mutation = self.get_mutation(tool)
        validated = mutation.validate(df, args)
        return mutation.execute(df, validated)

    # ---------- CodeEmitter protocol (used by script export) ----------

    def to_polars_code(self, tool: str, args: dict[str, Any]) -> str:
        return self.get_mutation(tool).to_polars_code(args)

    def helper_code(self, tools: set[str]) -> str:
        """Shared helper functions the exported script needs for these tools."""
        from app.agent.tools.mutations import NORMALIZE_HELPER_CODE

        return NORMALIZE_HELPER_CODE if "cast_column" in tools else ""
