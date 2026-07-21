"""AgentOrchestrator: the ReAct loop tying LLM, tools, sandbox and versioning.

One `run_turn` handles a user message end-to-end, publishing AgentEvents to
the session's bus. Destructive mutations pause the turn with a
confirmation_required event; `confirm_action` finishes the job.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Protocol

from google.genai import types as gt

from app.agent.chart_spec import validate_chart
from app.agent.confirmation import ConfirmationStore, PendingAction
from app.agent.events import AgentEvent
from app.agent.tools.base import ToolArgError
from app.agent.tools.dataset_generation import (
    GENERATE_DATASET_DECLARATION,
    GENERATE_DATASET_TOOL_NAME,
    DatasetSpecError,
    generate_dataframe,
)
from app.agent.tools.registry import ToolRegistry
from app.errors import AppError, SandboxTimeoutError, SandboxUnavailableError
from app.ingestion.models import DataProfile, FileMeta
from app.llm.client import GeminiClient, LLMTurn, ToolCall
from app.llm.prompts.system_agent import build_no_data_system_prompt, build_system_prompt
from app.sandbox.manager import ExecutorPool
from app.sessions.models import ChatMessage, MessageRole, Session, new_id
from app.sessions.store import MessageStore
from app.streaming.bus import EventBus
from app.versioning.version_manager import VersionManager

log = logging.getLogger(__name__)


class ProfileSaver(Protocol):
    """Implemented by ProfileService; lets the orchestrator persist file
    metadata for a generated dataset and re-profile after a mutation without
    importing app.dependencies (which imports AgentOrchestrator — cycle)."""

    def save_meta(self, session_id: str, meta: FileMeta) -> None: ...

    def get(self, session: Session) -> DataProfile: ...


class AgentOrchestrator:
    def __init__(
        self,
        llm: GeminiClient,
        registry: ToolRegistry,
        version_manager: VersionManager,
        messages: MessageStore,
        confirmations: ConfirmationStore,
        bus: EventBus,
        sandbox: ExecutorPool | None,
        profiles: ProfileSaver,
        *,
        max_iterations: int = 6,
        history_turns: int = 12,
        code_repair_attempts: int = 2,
        llm_deep: GeminiClient | None = None,
    ):
        self._llm = llm
        self._llm_deep = llm_deep
        self._registry = registry
        self._vm = version_manager
        self._messages = messages
        self._confirmations = confirmations
        self._bus = bus
        self._sandbox = sandbox
        self._profiles = profiles
        self._max_iterations = max_iterations
        self._history_turns = history_turns
        self._repair_attempts = code_repair_attempts
        self._running: dict[str, asyncio.Task] = {}

    def stop_turn(self, session_id: str) -> bool:
        """Cancel the turn currently running for a session, if any."""
        task = self._running.get(session_id)
        if task is not None and not task.done():
            task.cancel()
            return True
        return False

    # ------------------------------------------------------------------ turn

    async def run_turn(
        self,
        session: Session,
        profile: DataProfile | None,
        user_text: str,
        mode: str = "fast",
    ) -> None:
        turn_id = new_id()
        emit = lambda type_, payload=None: self._bus.publish(  # noqa: E731
            session.id, AgentEvent(type=type_, turn_id=turn_id, payload=payload or {})
        )
        emit("turn_started")

        # a new question invalidates any confirmation still hanging in the UI
        self._confirmations.cancel_all(session.id)

        self._messages.add(
            ChatMessage(session_id=session.id, role=MessageRole.USER, content=user_text)
        )

        task = asyncio.current_task()
        if task is not None:
            self._running[session.id] = task
        try:
            await self._agent_loop(session, profile, user_text, turn_id, emit, mode)
        except asyncio.CancelledError:
            log.info("turn stopped by user: session=%s", session.id)
        except AppError as e:
            log.warning("turn failed: %s %s", e.message_key, e.params)
            emit("error", e.to_payload()["error"])
        except Exception:
            log.exception("unexpected turn failure")
            emit("error", {"key": "error.internal", "params": {}})
        finally:
            emit("done")
            self._running.pop(session.id, None)

    async def _agent_loop(self, session, profile, user_text, turn_id, emit, mode="fast") -> None:
        if profile is None:
            system = build_no_data_system_prompt(session.language.value)
            declarations: list[dict[str, Any]] = [GENERATE_DATASET_DECLARATION]
        else:
            system = build_system_prompt(
                profile,
                session.language.value,
                session.current_version,
                lineage=self._version_lineage(session),
            )
            declarations = self._registry.declarations()
        contents = self._build_history(session)
        contents.append(gt.Content(role="user", parts=[gt.Part(text=user_text)]))

        await self._run_iterations(
            session,
            turn_id,
            emit,
            mode,
            system=system,
            declarations=declarations,
            contents=contents,
            executed_code=[],
            charts=[],
            code_failures=0,
            iterations_left=self._max_iterations,
        )

    async def _run_iterations(
        self,
        session,
        turn_id,
        emit,
        mode,
        *,
        system: str,
        declarations: list[dict[str, Any]],
        contents: list[gt.Content],
        executed_code: list[str],
        charts: list[dict[str, Any]],
        code_failures: int,
        iterations_left: int,
    ) -> None:
        """The ReAct cycle proper. Entered fresh by _agent_loop, and re-entered
        by _spawn_resume after a destructive mutation is confirmed/declined."""
        llm = self._llm_deep if (mode == "deep" and self._llm_deep is not None) else self._llm

        while iterations_left > 0:
            iterations_left -= 1
            turn: LLMTurn | None = None
            async for item in llm.generate_with_tools_stream(system, contents, declarations):
                if isinstance(item, LLMTurn):
                    turn = item
                else:
                    emit("token", {"text": item})  # already streamed live, nothing to re-emit
            assert turn is not None

            if not turn.tool_calls:
                text = turn.text.strip() or "…"
                if not turn.text.strip():
                    emit("token", {"text": text})  # nothing streamed at all — send the fallback
                self._save_assistant(session, text, executed_code, charts, emit, turn_id)
                return

            # record the model's move in history (empty parts would 400 on resend)
            if turn.raw_parts:
                contents.append(gt.Content(role="model", parts=turn.raw_parts))
            responses: list[gt.Part] = []

            for call in turn.tool_calls:
                outcome = await self._dispatch(
                    session, call, emit, executed_code, charts, code_failures
                )
                if isinstance(outcome, PendingAction):
                    # paused for user confirmation — stash the loop state so
                    # confirm/cancel can continue this plan where it stopped
                    outcome.resume = {
                        "system": system,
                        "declarations": declarations,
                        "contents": contents,
                        "responses_so_far": responses,
                        "executed_code": executed_code,
                        "charts": charts,
                        "code_failures": code_failures,
                        "iterations_left": max(iterations_left, 1),
                        "mode": mode,
                    }
                    return
                response_payload, failed = outcome
                if failed and self._registry.is_run_code(call.name):
                    code_failures += 1
                    if code_failures > self._repair_attempts:
                        response_payload = {
                            "error": "Too many failed code attempts. Explain to the user "
                            "what you tried and what failed; do not call run_analysis_code again."
                        }
                responses.append(
                    gt.Part.from_function_response(name=call.name, response=response_payload)
                )

            contents.append(gt.Content(role="user", parts=responses))

        # iteration cap
        emit("token", {"text": ""})
        emit("error", {"key": "error.agent_loop_limit", "params": {}})
        self._save_assistant(session, "", executed_code, charts, emit, turn_id)

    # -------------------------------------------------------------- dispatch

    async def _dispatch(
        self, session, call: ToolCall, emit, executed_code, charts, code_failures
    ) -> tuple[dict, bool] | PendingAction:
        """Run one tool call. Returns (function_response, failed), or the
        PendingAction when the turn pauses for a user confirmation."""
        name, args = call.name, call.args or {}
        emit("tool_status", {"tool": name, "args": _safe_args(args)})

        # ---- analysis tools (instant, in-process) ----
        if self._registry.is_analysis(name):
            try:
                df = self._vm.load_version(session)
                result = self._registry.get_analysis(name).run(df, args)
            except ToolArgError as e:
                return {"error": str(e)}, True
            except AppError:
                raise
            except Exception as e:
                log.exception("analysis tool %s failed", name)
                return {"error": f"{type(e).__name__}: {e}"}, True
            if result.chart:
                spec = validate_chart(result.chart)
                if spec:
                    payload = spec.model_dump()
                    charts.append(payload)
                    emit("chart", payload)
            return {"data": _truncate_for_llm(result.data)}, False

        # ---- sandboxed code ----
        if self._registry.is_run_code(name):
            return await self._run_code(session, args, emit, executed_code, charts)

        # ---- mutations ----
        if self._registry.is_mutation(name):
            return await self._handle_mutation(session, name, args, emit)

        # ---- revert ----
        if self._registry.is_revert(name):
            return await self._handle_revert(session, args, emit)

        # ---- generate a sample dataset (no-data mode only) ----
        if name == GENERATE_DATASET_TOOL_NAME:
            return await self._handle_generate_dataset(session, args, emit)

        return {"error": f"Unknown tool {name!r}."}, True

    async def _handle_generate_dataset(self, session, args, emit) -> tuple[dict, bool]:
        try:
            df = generate_dataframe(args.get("columns") or [], args.get("row_count"))
        except DatasetSpecError as e:
            return {"error": str(e)}, True

        filename = (args.get("filename") or "generated_data.csv").strip() or "generated_data.csv"
        self._profiles.save_meta(
            session.id, FileMeta(filename=filename, size_bytes=0, format="csv")
        )
        session.filename = filename
        event = await self._vm.record_upload(session, df, {"filename": filename, "rows": df.height})

        payload = _version_payload(event, df)
        emit("version_created", payload)
        self._messages.add(
            ChatMessage(
                session_id=session.id,
                role=MessageRole.SYSTEM,
                content="",
                meta={"version_created": payload},
            )
        )
        return {
            "created": True,
            "filename": filename,
            "rows": df.height,
            "columns": df.columns,
        }, False

    async def _handle_revert(self, session, args, emit) -> tuple[dict, bool]:
        try:
            target = int(args.get("target_version"))
        except (TypeError, ValueError):
            return {"error": "'target_version' must be an integer version number."}, True
        if target == session.current_version:
            return {
                "error": f"The data is already at v{target}; no revert needed.",
            }, True
        before = session.current_version
        try:
            event, df = await self._vm.revert(session, target)
        except AppError as e:
            return {"error": f"Cannot revert: {e.message_key} {e.params}"}, True
        if event.version != before:
            payload = _version_payload(event, df)
            emit("version_created", payload)
            self._messages.add(
                ChatMessage(
                    session_id=session.id,
                    role=MessageRole.SYSTEM,
                    content="",
                    meta={"version_created": payload},
                )
            )
        return {
            "reverted_to": target,
            "new_version": event.version,
            "rows": df.height,
            "columns": df.columns,
        }, False

    async def _run_code(self, session, args, emit, executed_code, charts) -> tuple[dict, bool]:
        code = (args.get("code") or "").strip()
        if not code:
            return {"error": "run_analysis_code requires a non-empty 'code' argument."}, True
        if self._sandbox is None or not self._sandbox.available:
            return {
                "error": "Code execution is unavailable right now. Use the other analysis "
                "tools (value_counts, group_aggregate, describe_column, correlation, show_rows)."
            }, True
        try:
            result = await self._sandbox.execute(code, session.id, session.current_version)
        except SandboxTimeoutError:
            return {"error": "Code timed out (15s limit). Write something faster — aggregate before iterating."}, True
        except SandboxUnavailableError:
            return {"error": "Code execution is temporarily unavailable."}, True

        executed_code.append(code)

        if not result.ok:
            error_text = (result.error or "execution failed")[-2000:]
            emit("code", {"code": code, "purpose": args.get("purpose", ""), "output": error_text})
            return {"error": error_text}, True
        if result.chart:
            spec = validate_chart(result.chart)
            if spec:
                payload = spec.model_dump()
                charts.append(payload)
                emit("chart", payload)
        output = result.stdout[-2000:] if result.stdout else ""
        if result.result:
            try:
                rendered = json.dumps(result.result, ensure_ascii=False, indent=1, default=str)[:1500]
                output = f"{output}\n{rendered}" if output else rendered
            except (TypeError, ValueError):
                pass
        emit("code", {"code": code, "purpose": args.get("purpose", ""), "output": output})
        return {
            "result": _truncate_for_llm(result.result),
            "stdout": result.stdout[-2000:] if result.stdout else "",
        }, False

    async def _handle_mutation(
        self, session, name, args, emit
    ) -> tuple[dict, bool] | PendingAction:
        tool = self._registry.get_mutation(name)
        try:
            df = self._vm.load_version(session)
            validated = tool.validate(df, args)
            preview = tool.preview(df, validated)
        except ToolArgError as e:
            return {"error": str(e)}, True
        except Exception as e:
            log.exception("mutation preview %s failed", name)
            return {"error": f"{type(e).__name__}: {e}"}, True

        if tool.destructive:
            action = self._confirmations.put(
                PendingAction(
                    session_id=session.id,
                    tool=name,
                    args=validated,
                    preview_payload=preview.to_payload(),
                    base_version=session.current_version,
                )
            )
            emit(
                "confirmation_required",
                {
                    "action_id": action.id,
                    "tool": name,
                    "new_version": session.current_version + 1,
                    **preview.to_payload(),
                },
            )
            self._messages.add(
                ChatMessage(
                    session_id=session.id,
                    role=MessageRole.ASSISTANT,
                    content="",
                    meta={
                        "confirmation": {
                            "action_id": action.id,
                            "tool": name,
                            "new_version": session.current_version + 1,
                            **preview.to_payload(),
                        }
                    },
                )
            )
            return action  # pause the turn; confirm/cancel resumes the plan

        # non-destructive: apply immediately
        try:
            event, df = await self._vm.apply_mutation(
                session,
                tool.name,
                validated,
                tool.summary_key,
                preview.summary_params,
                expected_parent=session.current_version,
            )
        except AppError:
            raise
        except Exception as e:
            log.exception("mutation apply %s failed", tool.name)
            return {"error": f"{type(e).__name__}: {e}"}, True
        payload = _version_payload(event, df)
        emit("version_created", payload)
        self._messages.add(
            ChatMessage(
                session_id=session.id,
                role=MessageRole.SYSTEM,
                content="",
                meta={"version_created": payload},
            )
        )
        return {"applied": True, "new_version": event.version, **preview.to_payload()}, False

    # ---------------------------------------------------------- confirm path

    async def confirm_action(self, session: Session, action_id: str) -> dict[str, Any]:
        """User pressed 'Yes' on a destructive mutation. Applies it, then
        resumes the paused agent plan (if any) in a background turn."""
        action = self._confirmations.consume(session.id, action_id, session.current_version)
        tool = self._registry.get_mutation(action.tool)
        event, df = await self._vm.apply_mutation(
            session,
            action.tool,
            action.args,
            tool.summary_key,
            action.preview_payload.get("summary_params", {}),
            expected_parent=action.base_version,
        )
        payload = _version_payload(event, df)
        self._bus.publish(
            session.id,
            AgentEvent(type="version_created", turn_id=new_id(), payload=payload),
        )
        self._messages.add(
            ChatMessage(
                session_id=session.id,
                role=MessageRole.SYSTEM,
                content="",
                meta={"version_created": payload},
            )
        )
        self._spawn_resume(
            session,
            action,
            {
                "applied": True,
                "new_version": event.version,
                "rows": df.height,
                "columns": df.columns,
            },
        )
        return payload

    def cancel_action(self, session: Session, action_id: str) -> bool:
        """User pressed 'No'. The paused plan resumes with a declined response
        so the model can adapt instead of silently dying."""
        action = self._confirmations.cancel(session.id, action_id)
        if action is None:
            return False
        self._spawn_resume(
            session,
            action,
            {
                "cancelled": True,
                "note": "The user DECLINED this change. Do not retry it. Continue the rest "
                "of the task without this step, or briefly explain the alternatives.",
            },
        )
        return True

    def _spawn_resume(self, session: Session, action: PendingAction, response: dict) -> None:
        """Continue a paused agent plan as a fresh background turn."""
        state = action.resume
        if not state:
            return
        if (task := self._running.get(session.id)) is not None and not task.done():
            return  # a newer turn is already running; don't fight it
        turn_id = new_id()
        emit = lambda type_, payload=None: self._bus.publish(  # noqa: E731
            session.id, AgentEvent(type=type_, turn_id=turn_id, payload=payload or {})
        )

        contents: list[gt.Content] = state["contents"]
        parts = [
            *state["responses_so_far"],
            gt.Part.from_function_response(name=action.tool, response=response),
        ]
        contents.append(gt.Content(role="user", parts=parts))

        # the data (and therefore profile + lineage) changed — rebuild the prompt
        system = state["system"]
        try:
            profile = self._profiles.get(session)
            system = build_system_prompt(
                profile,
                session.language.value,
                session.current_version,
                lineage=self._version_lineage(session),
            )
        except Exception:  # profiling hiccup: stale prompt is still workable
            log.exception("resume: could not rebuild system prompt")

        async def go() -> None:
            emit("turn_started")
            try:
                await self._run_iterations(
                    session,
                    turn_id,
                    emit,
                    state["mode"],
                    system=system,
                    declarations=state["declarations"],
                    contents=contents,
                    executed_code=state["executed_code"],
                    charts=state["charts"],
                    code_failures=state["code_failures"],
                    iterations_left=state["iterations_left"],
                )
            except asyncio.CancelledError:
                log.info("resumed turn stopped by user: session=%s", session.id)
            except AppError as e:
                log.warning("resumed turn failed: %s %s", e.message_key, e.params)
                emit("error", e.to_payload()["error"])
            except Exception:
                log.exception("unexpected resumed-turn failure")
                emit("error", {"key": "error.internal", "params": {}})
            finally:
                emit("done")
                self._running.pop(session.id, None)

        task = asyncio.get_running_loop().create_task(go())
        self._running[session.id] = task

    # ------------------------------------------------------------------ misc

    def _version_lineage(self, session: Session) -> list[str]:
        """Compact one-line-per-version history for the system prompt."""
        from app.versioning.events import EventKind

        lines: list[str] = []
        for e in self._vm.list_events(session.id):
            if e.kind == EventKind.REVERT:
                desc = f"revert to v{e.target_version}"
            elif e.kind == EventKind.UPLOAD:
                desc = f"upload {e.summary_params.get('filename', '')}".strip()
            else:
                args = ", ".join(f"{k}={v}" for k, v in (e.args or {}).items())
                desc = f"{e.tool}({args[:100]})"
            marker = "  <- CURRENT" if e.version == session.current_version else ""
            lines.append(f"v{e.version}: {desc} -> {e.row_count_after}x{e.col_count_after}{marker}")
        return lines

    def _build_history(self, session: Session) -> list[gt.Content]:
        history = self._messages.list(session.id, limit=self._history_turns * 2)
        contents: list[gt.Content] = []
        for message in history:
            if message.role == MessageRole.USER:
                contents.append(gt.Content(role="user", parts=[gt.Part(text=message.content)]))
            elif message.role == MessageRole.ASSISTANT and message.content:
                contents.append(gt.Content(role="model", parts=[gt.Part(text=message.content)]))
        return contents

    def _save_assistant(self, session, text, executed_code, charts, emit, turn_id) -> None:
        message = ChatMessage(
            session_id=session.id,
            role=MessageRole.ASSISTANT,
            content=text,
            code="\n\n# ---\n\n".join(executed_code) if executed_code else None,
            chart=charts[-1] if charts else None,
        )
        self._messages.add(message)
        emit("message_saved", {"message_id": message.id})


def _version_payload(event, df) -> dict[str, Any]:
    return {
        "version": event.version,
        "parent_version": event.parent_version,
        "kind": event.kind.value,
        "summary_key": event.summary_key,
        "summary_params": event.summary_params,
        "row_count": df.height,
        "col_count": df.width,
    }


def _safe_args(args: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for k, v in args.items():
        if k == "code":
            continue  # streamed separately via the code event
        out[k] = v if isinstance(v, (int, float, bool)) else str(v)[:120]
    return out


def _truncate_for_llm(data: Any, limit: int = 8000) -> Any:
    """Keep tool payloads inside a sane token budget."""
    text = json.dumps(data, ensure_ascii=False, default=str)
    if len(text) <= limit:
        return data
    return {"truncated": True, "preview": text[:limit]}
