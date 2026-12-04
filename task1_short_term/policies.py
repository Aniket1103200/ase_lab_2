"""Custom context policies for Task 1.

Design responsibilities
-----------------------
SlidingWindow
    Keeps the system/memory/task/summary messages and the newest whole step-groups.
    It returns a filtered view and never mutates the agent's history.

ObservationShaping
    Keeps the conversation structure intact but returns shortened copies of older
    observation messages. Tool-call pairing is preserved because assistant messages
    and tool_call_ids are left untouched.

CompactionScratchpad
    Compacts older step-groups into a structured summary, persists that summary in the
    task notes file, and replaces the older history in place with one summary message.

All options come from ``--policy-options`` as a JSON object.
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from typing import Any, Iterable

from common.llm_client import count_tokens
from mini_agent.policies import POLICIES, ContextPolicy, Message

PINNED_KINDS = {"system", "memory", "task", "summary"}
SCRATCHPAD_BEGIN = "<!-- BEGIN CONTEXT-SCRATCHPAD -->"
SCRATCHPAD_END = "<!-- END CONTEXT-SCRATCHPAD -->"


def _messages_tokens(messages: Iterable[Message]) -> int:
    return sum(message.tokens for message in messages)


def _pinned_messages(messages: list[Message]) -> list[Message]:
    return [message for message in messages if message.kind in PINNED_KINDS]


def _conversation_groups(messages: list[Message]) -> list[tuple[int, list[Message]]]:
    groups: list[tuple[int, list[Message]]] = []
    positions: dict[int, int] = {}
    for message in messages:
        if message.kind in PINNED_KINDS:
            continue
        if message.step not in positions:
            positions[message.step] = len(groups)
            groups.append((message.step, []))
        groups[positions[message.step]][1].append(message)
    return groups


def _flatten_groups(groups: Iterable[tuple[int, list[Message]]]) -> list[Message]:
    return [message for _, group in groups for message in group]


def _truncate_text(text: str, max_chars: int, head_ratio: float = 0.7) -> str:
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    marker = f"\n... [{len(text) - max_chars} characters omitted] ...\n"
    head = max(0, int(max_chars * head_ratio))
    tail = max(0, max_chars - head)
    return text[:head] + marker + (text[-tail:] if tail else "")


def _truncate_to_tokens(text: str, max_tokens: int, head_ratio: float = 0.7) -> str:
    if max_tokens <= 0 or count_tokens(text) <= max_tokens:
        return text
    marker = "\n... [content shortened to fit the context budget] ...\n"
    marker_tokens = count_tokens(marker)
    budget = max(1, max_tokens - marker_tokens)
    low, high, best = 0, len(text), 0
    while low <= high:
        middle = (low + high) // 2
        if count_tokens(text[:middle]) <= budget:
            best = middle
            low = middle + 1
        else:
            high = middle - 1
    if best <= 0:
        return marker.strip()
    head = int(best * head_ratio)
    tail = best - head
    return text[:head] + marker + (text[-tail:] if tail else "")


def _shape_json_value(value: Any, options: dict[str, Any]) -> Any:
    head_chars = int(options.get("head_chars", 700))
    tail_chars = int(options.get("tail_chars", 300))
    max_items = max(1, int(options.get("max_list_items", 40)))
    if isinstance(value, str):
        return _truncate_text(value, head_chars + tail_chars, head_chars / max(1, head_chars + tail_chars))
    if isinstance(value, list):
        items = [_shape_json_value(item, options) for item in value[:max_items]]
        if len(value) > max_items:
            items.append(f"... [{len(value) - max_items} items omitted] ...")
        return items
    if isinstance(value, dict):
        return {key: _shape_json_value(item, options) for key, item in value.items()}
    return value


def _shape_observation(content: str, options: dict[str, Any]) -> str:
    if not content:
        return content
    max_tokens = int(options.get("max_observation_tokens", 400))
    try:
        parsed = json.loads(content)
        shaped = json.dumps(_shape_json_value(parsed, options), ensure_ascii=False)
    except (json.JSONDecodeError, TypeError, ValueError):
        shaped = _truncate_text(
            content,
            int(options.get("head_chars", 700)) + int(options.get("tail_chars", 300)),
            int(options.get("head_chars", 700))
            / max(1, int(options.get("head_chars", 700)) + int(options.get("tail_chars", 300))),
        )
    return _truncate_to_tokens(shaped, max_tokens)


class SlidingWindow(ContextPolicy):
    """Send pinned messages plus only the newest configured number of step-groups."""

    name = "sliding_window"

    def __init__(self, ctx, **options: Any) -> None:
        super().__init__(ctx, **options)
        self.keep_last_steps = max(1, int(options.get("keep_last_steps", 6)))
        self.max_context_tokens = int(options.get("max_context_tokens", 6000))
        self.prepares = 0
        self.last_steps_sent = 0
        self.last_steps_dropped = 0
        self.last_messages_sent = 0
        self.last_context_tokens = 0
        self.max_context_tokens_seen = 0

    def prepare(self, messages: list[Message], step: int) -> list[Message]:
        pinned = _pinned_messages(messages)
        groups = _conversation_groups(messages)
        selected: list[tuple[int, list[Message]]] = []
        used_tokens = _messages_tokens(pinned)
        for group in reversed(groups):
            group_tokens = _messages_tokens(group[1])
            if selected and len(selected) >= self.keep_last_steps:
                break
            if (selected and self.max_context_tokens > 0
                    and used_tokens + group_tokens > self.max_context_tokens):
                break
            selected.append(group)
            used_tokens += group_tokens
        selected.reverse()
        to_send = pinned + _flatten_groups(selected)

        self.prepares += 1
        self.last_steps_sent = len(selected)
        self.last_steps_dropped = max(0, len(groups) - len(selected))
        self.last_messages_sent = len(to_send)
        self.last_context_tokens = _messages_tokens(to_send)
        self.max_context_tokens_seen = max(self.max_context_tokens_seen, self.last_context_tokens)
        return to_send

    def stats(self) -> dict:
        return {
            "policy": self.name,
            "keep_last_steps": self.keep_last_steps,
            "max_context_tokens": self.max_context_tokens,
            "prepares": self.prepares,
            "last_steps_sent": self.last_steps_sent,
            "last_steps_dropped": self.last_steps_dropped,
            "last_messages_sent": self.last_messages_sent,
            "last_context_tokens": self.last_context_tokens,
            "max_context_tokens_seen": self.max_context_tokens_seen,
        }


class ObservationShaping(ContextPolicy):
    """Send shortened copies of older observations while preserving tool-call pairing."""

    name = "observation_shaping"

    def __init__(self, ctx, **options: Any) -> None:
        super().__init__(ctx, **options)
        self.max_observation_tokens = int(options.get("max_observation_tokens", 400))
        self.keep_recent_full = max(0, int(options.get("keep_recent_full", 2)))
        self.head_chars = int(options.get("head_chars", 700))
        self.tail_chars = int(options.get("tail_chars", 300))
        self.max_list_items = max(1, int(options.get("max_list_items", 40)))
        self.prepares = 0
        self.total_observations_shaped = 0
        self.last_observations_shaped = 0
        self.last_tokens_before = 0
        self.last_tokens_after = 0

    def prepare(self, messages: list[Message], step: int) -> list[Message]:
        shaped_options = {
            "max_observation_tokens": self.max_observation_tokens,
            "head_chars": self.head_chars,
            "tail_chars": self.tail_chars,
            "max_list_items": self.max_list_items,
        }
        observation_indices = [
            index for index, message in enumerate(messages) if message.kind == "observation"
        ]
        if self.keep_recent_full:
            observation_indices = observation_indices[:-self.keep_recent_full]

        to_send = list(messages)
        shaped_count = 0
        tokens_before = _messages_tokens(messages)
        for index in observation_indices:
            message = messages[index]
            content = message.content or ""
            if count_tokens(content) <= self.max_observation_tokens:
                continue
            shaped = _shape_observation(content, shaped_options)
            to_send[index] = replace(message, content=shaped)
            shaped_count += 1

        self.prepares += 1
        self.last_observations_shaped = shaped_count
        self.total_observations_shaped += shaped_count
        self.last_tokens_before = tokens_before
        self.last_tokens_after = _messages_tokens(to_send)
        return to_send

    def stats(self) -> dict:
        return {
            "policy": self.name,
            "max_observation_tokens": self.max_observation_tokens,
            "keep_recent_full": self.keep_recent_full,
            "prepares": self.prepares,
            "total_observations_shaped": self.total_observations_shaped,
            "last_observations_shaped": self.last_observations_shaped,
            "last_tokens_before": self.last_tokens_before,
            "last_tokens_after": self.last_tokens_after,
        }


class CompactionScratchpad(ContextPolicy):
    """Compact older history into a persistent structured scratchpad."""

    name = "compaction_scratchpad"

    def __init__(self, ctx, **options: Any) -> None:
        super().__init__(ctx, **options)
        self.max_context_tokens = int(options.get("max_context_tokens", 6000))
        self.keep_recent_steps = max(1, int(options.get("keep_recent_steps", 4)))
        self.summary_max_chars = int(options.get("summary_max_chars", 6000))
        self.summary_input_chars = int(options.get("summary_input_chars", 12000))
        self.scratchpad = ""
        self.compactions = 0
        self.last_steps_summarized = 0
        self.last_messages_dropped = 0
        self.last_tokens_before = 0
        self.last_tokens_after = 0

    def prepare(self, messages: list[Message], step: int) -> list[Message]:
        tokens_before = _messages_tokens(messages)
        self.last_tokens_before = tokens_before
        if self.max_context_tokens > 0 and tokens_before <= self.max_context_tokens:
            self.last_tokens_after = tokens_before
            return list(messages)

        pinned = _pinned_messages(messages)
        groups = _conversation_groups(messages)
        if len(groups) <= self.keep_recent_steps:
            self.last_tokens_after = tokens_before
            return list(messages)

        old_groups = groups[:-self.keep_recent_steps]
        recent_groups = groups[-self.keep_recent_steps:]
        previous_scratchpad = self.scratchpad or self._read_scratchpad_from_notes()
        summary = self._summarize(previous_scratchpad, old_groups)
        self.scratchpad = summary
        self._write_scratchpad(summary)

        pinned_without_summary = [message for message in pinned if message.kind != "summary"]
        summary_message = Message(
            role="user",
            content=f"Persistent scratchpad (compacted history):\n{summary}",
            kind="summary",
            step=0,
        )
        messages[:] = pinned_without_summary + [summary_message] + _flatten_groups(recent_groups)

        self.compactions += 1
        self.last_steps_summarized = len(old_groups)
        self.last_messages_dropped = sum(len(group) for _, group in old_groups)
        self.last_tokens_after = _messages_tokens(messages)
        return list(messages)

    def _summarize(self, previous_scratchpad: str, old_groups: list[tuple[int, list[Message]]]) -> str:
        transcript = self._render_groups(old_groups)
        transcript = _truncate_text(transcript, self.summary_input_chars, 0.7)
        prompt = (
            "Compact the older part of this agent trajectory into a persistent scratchpad.\n"
            "Keep concrete facts, file paths, commands, failures, and the next useful action.\n"
            "Do not call tools. Answer with exactly these three labelled sections:\n"
            "STATE: ...\n"
            "NEXT STEPS: ...\n"
            "LEARNINGS: ...\n\n"
            f"Previous scratchpad:\n{previous_scratchpad or '(none)'}\n\n"
            f"Older conversation:\n{transcript}"
        )
        try:
            answer = self.ctx.llm.chat(
                [{"role": "system", "content": "You maintain a compact, factual agent scratchpad."},
                 {"role": "user", "content": prompt}],
                tag="compaction",
            )
            summary = (answer.content or "").strip()
        except Exception as exc:
            self._log({"type": "policy_event", "policy": self.name,
                       "event": "compaction_summary_failed", "error": repr(exc)[:300]})
            summary = ""
        if not summary:
            summary = self._fallback_summary(old_groups)
        return _truncate_text(summary, self.summary_max_chars, 0.8)

    @staticmethod
    def _render_groups(groups: list[tuple[int, list[Message]]]) -> str:
        lines: list[str] = []
        for step, group in groups:
            for message in group:
                content = (message.content or "").strip()
                content = _truncate_text(content, 1000, 0.75)
                tool_names = ", ".join(
                    call.get("function", {}).get("name", "?") for call in message.tool_calls
                )
                suffix = f" tools={tool_names}" if tool_names else ""
                lines.append(f"[step {step}] {message.role}/{message.kind}{suffix}: {content}")
        return "\n".join(lines)

    @staticmethod
    def _fallback_summary(old_groups: list[tuple[int, list[Message]]]) -> str:
        lines = ["STATE: Earlier conversation was compacted."]
        for step, group in old_groups:
            for message in group:
                content = " ".join((message.content or "").split())
                if content:
                    lines.append(f"- step {step} {message.kind}: {content[:240]}")
        lines.append("NEXT STEPS: Continue from the recent conversation; re-read files if details are missing.")
        lines.append("LEARNINGS: The compacted details above are the durable facts from earlier steps.")
        return "\n".join(lines)

    def _read_notes(self) -> str:
        try:
            return self.ctx.notes_read() or ""
        except Exception:
            return ""

    def _read_scratchpad_from_notes(self) -> str:
        notes = self._read_notes()
        match = re.search(
            re.escape(SCRATCHPAD_BEGIN) + r"(.*?)" + re.escape(SCRATCHPAD_END),
            notes,
            re.DOTALL,
        )
        return match.group(1).strip() if match else ""

    def _write_scratchpad(self, summary: str) -> None:
        notes = self._read_notes()
        agent_notes = re.sub(
            re.escape(SCRATCHPAD_BEGIN) + r".*?" + re.escape(SCRATCHPAD_END),
            "",
            notes,
            flags=re.DOTALL,
        ).strip()
        section = f"{SCRATCHPAD_BEGIN}\n{summary.strip()}\n{SCRATCHPAD_END}"
        updated = f"{agent_notes}\n\n{section}" if agent_notes else section
        try:
            self.ctx.notes_write(updated)
        except Exception as exc:
            self._log({"type": "policy_event", "policy": self.name,
                       "event": "scratchpad_write_failed", "error": repr(exc)[:300]})

    def _log(self, entry: dict) -> None:
        try:
            self.ctx.log(entry)
        except Exception:
            pass

    def stats(self) -> dict:
        return {
            "policy": self.name,
            "max_context_tokens": self.max_context_tokens,
            "keep_recent_steps": self.keep_recent_steps,
            "compactions": self.compactions,
            "last_steps_summarized": self.last_steps_summarized,
            "last_messages_dropped": self.last_messages_dropped,
            "last_tokens_before": self.last_tokens_before,
            "last_tokens_after": self.last_tokens_after,
            "scratchpad_chars": len(self.scratchpad),
        }


POLICIES[SlidingWindow.name] = SlidingWindow
POLICIES[ObservationShaping.name] = ObservationShaping
POLICIES[CompactionScratchpad.name] = CompactionScratchpad
