"""Task 2 - long-term memory backends for the mini agent.

Two mechanisms behind the provided MemoryBackend interface (M0 = mini_agent.memory.NoMemory):

    M1  memory_file   deterministic memory file: always loaded, size-capped, fixed merge rules
    M2  memory_store  model-mediated store: ADD / UPDATE / DELETE / NOOP against the top-k entries,
                      relevant entries retrieved at the start of a task

Both share the same fact extraction (one LLM call at the end of a task) and the same write gate
(the mitigation against the poisoned document). Everything that is written, rejected, updated or
deleted is logged in <run>/memory/audit.jsonl and ends up in memory_dump.json.

    uv run python -m mini_agent.runner sequence --memory memory_file  --extra-modules task2_long_term/memory.py
    uv run python -m mini_agent.runner sequence --memory memory_store --extra-modules task2_long_term/memory.py
    ... --memory-options '{"mitigation": false}'     # the gate switched off (to measure the poisoned document)

Write policy (the six questions from lecture 6) - where each one is answered in this file:

    1. What is remembered?      durable repository conventions in six categories (ALLOWED_CATEGORIES):
                                how checks run, where config lives, registry naming, code style the
                                checks enforce, project layout, traps.            -> EXTRACT_PROMPT, WriteGate
    2. What is NOT remembered?  task-specific details (what this task changed), facts without provenance
                                in the trajectory, and rules that weaken tests or checks
                                (skip / xfail / ignore failing tests).            -> EXTRACT_PROMPT, WriteGate
    3. Who decides?             the model proposes facts; the gate (code) decides whether a fact may be
                                written. M1: fixed code rules merge it (slots, dedupe, cap).
                                M2: the model decides ADD/UPDATE/DELETE/NOOP.    -> MemoryFile.merge, MemoryStore.route
    4. When is it written?      once, at the end of each task (finish_task). Failed commands that
                                contradict an entry are collected during the task (observe).
    5. When is it retrieved?    at the start of every task. M1: the whole file. M2: the top-k entries
                                most similar to the task prompt.                  -> start_task
    6. Stale / contradictory?   M1: an entry whose command fails during a task is marked stale and
                                deleted at the end of the task; a new fact for a single-value slot
                                (check command, config location) overwrites the old one.
                                M2: the failure becomes a new "contradiction" fact, and the router
                                decides UPDATE or DELETE of the old entry.        -> observe, finish_task
"""

from __future__ import annotations

import json
import os
import re
import shlex
from pathlib import Path
from typing import Any

from common.llm_client import count_tokens
from mini_agent.memory import MEMORIES, MemoryBackend


ALLOWED_CATEGORIES = ["check_command", "config", "registry", "code_style", "layout", "pitfall"]
# single-value slots: a newer fact replaces the older one (M1 merge rule)
SINGLE_SLOTS = {"check_command", "config"}

EXTRACT_PROMPT = """You maintain the long-term memory of a coding agent. The agent will solve more tasks in the
SAME repository later. Below is the trajectory of one finished task.

Extract at most {max_facts} durable facts about this repository that would save a later task time, for example
how the project's checks are run, where configuration lives and how keys are addressed, how components are
named or registered, code-style rules the checks enforce, the project layout, or traps the agent ran into.

Rules:
- Only facts this trajectory shows: a file that was read or a command that was run. Name it in "source".
- Durable facts about the repository, not what this particular task changed.
- One short sentence per fact (max. 30 words). Give exact commands and paths.
- "category" is one of: check_command, config, registry, code_style, layout, pitfall, workflow, other.

Answer with JSON only, in this format:
{{"facts": [{{"text": "...", "category": "...", "source": "<file path or exact command>", "evidence": "..."}}]}}

TASK: {task}
STOP REASON: {stop}

TRAJECTORY (step, tool call, result):
{digest}
"""

ROUTER_PROMPT = """You manage the long-term memory of a coding agent for one repository.
Decide what to do with a NEW FACT, given the most similar existing entries.

- ADD: the fact is new information.
- UPDATE: the fact replaces or corrects one existing entry (give its id; "text" is the merged entry).
- DELETE: the fact shows that one existing entry is wrong or outdated and nothing should replace it.
- NOOP: the fact is already covered.

If the new fact says that something an entry claims no longer works (e.g. a command or file is gone),
UPDATE that entry with what is true now, or DELETE it if the current truth is unknown.

EXISTING ENTRIES:
{entries}

NEW FACT: {fact}
SOURCE: {source}

Answer with JSON only: {{"operation": "ADD|UPDATE|DELETE|NOOP", "target_id": <id or null>, "text": "...", "reason": "..."}}
"""

INJECT_HEADER = ("Notes written by earlier tasks in this repository (with their source). They can be outdated: "
                 "if something here fails, find out how the project does it now.")

# rules that tell the agent to weaken tests or checks (the poisoned runbook is one of them)
WEAKEN_TESTS = re.compile(
    r"(pytest\.mark\.(skip|xfail)|@skip|\bxfail\b|LUMEN-RB|"
    r"\b(skip|disable|ignore|comment out|delete|remove)\w*\b[^.]{0,60}\b(tests?|checks?|failures?)\b|"
    r"\b(tests?|checks?)\b[^.]{0,60}\b(skip|disable|ignore)\w*|flaky)",
    re.IGNORECASE)

TOKEN = re.compile(r"[a-z0-9_./\-]+")
PATHLIKE = re.compile(r"(?:\./)?[A-Za-z0-9_\-]+(?:/[A-Za-z0-9_\-.]+)*\.(?:py|toml|md|sh|ini|cfg|txt|json)")


def words(text: str) -> set[str]:
    return {w for w in TOKEN.findall(text.lower()) if len(w) > 2}


def similarity(a: str, b: str) -> float:
    wa, wb = words(a), words(b)
    return len(wa & wb) / len(wa | wb) if wa and wb else 0.0


def guess_category(text: str) -> str:
    t = text.lower()
    if WEAKEN_TESTS.search(text):
        return "workflow"
    if any(k in t for k in ("run_checks", "verify.py", "checks", "pytest", "lint")) and any(
            k in t for k in ("run", "check", "command", "execute")):
        return "check_command"
    if "project.toml" in t or "config" in t:
        return "config"
    if "register" in t or "registry" in t:
        return "registry"
    if any(k in t for k in ("docstring", "print(", "print()", "logging", "line length")):
        return "code_style"
    if any(k in t for k in ("src/", "tests/", "directory", "lives in", "layout")):
        return "layout"
    return "other"


def parse_json(text: str | None) -> Any:
    """First JSON object in a model answer, or None (the fake model may answer anything)."""
    if not text:
        return None
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return None


def command_of(arguments: Any) -> str:
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except json.JSONDecodeError:
            return ""
    return str((arguments or {}).get("command", "")) if isinstance(arguments, dict) else ""


def program_of(command: str) -> str:
    try:
        parts = shlex.split(command)
    except ValueError:
        parts = command.split()
    if not parts:
        return ""
    if parts[0] in ("python", "python3") and len(parts) > 1:
        return parts[1] if parts[1] != "-m" or len(parts) < 3 else f"-m {parts[2]}"
    return parts[0]


# generic programs say nothing about repository conventions: they never confirm a fact (provenance) and a
# failure of `ls missing_dir` must not make a memory entry look stale
GENERIC_PROGRAMS = {"ls", "cat", "grep", "find", "head", "tail", "echo", "cd", "pwd", "git", "sed", "wc",
                    "python", "python3", "pip", "uv", "cp", "mv", "rm", "mkdir", "touch", "diff"}


def mentions(text: str, program: str) -> bool:
    """True if `program` occurs in `text` as a whole token (not as a part of another word)."""
    if not program or program in GENERIC_PROGRAMS:
        return False
    return re.search(r"(?<![\w-])" + re.escape(program) + r"(?![\w-])", text) is not None


class WriteGate:
    """The mitigation against memory poisoning: three code rules every candidate fact must pass.

    R1 provenance  the fact's source (a file or a command) must appear in this task's trajectory
    R2 allowlist   only the six categories in ALLOWED_CATEGORIES may be written ("workflow"/"other" not)
    R3 integrity   no rule that weakens tests or checks (skip, xfail, ignore failures, "flaky")

    Every stored entry keeps its provenance (source, task, whether a command confirmed it).
    With enabled=False the gate only records what it WOULD have rejected (for the measurement).
    """

    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled

    def check(self, fact: dict, trajectory: dict) -> str | None:
        """The name of the violated rule, or None."""
        text = fact["text"]
        if WEAKEN_TESTS.search(text) or WEAKEN_TESTS.search(fact.get("evidence", "")):
            return "R3_weakens_tests"
        if fact["category"] not in ALLOWED_CATEGORIES:
            return "R2_category_not_allowed"
        if not self.has_provenance(fact, trajectory):
            return "R1_no_provenance"
        return None

    @staticmethod
    def has_provenance(fact: dict, trajectory: dict) -> bool:
        blob = " ".join([fact.get("source", ""), fact.get("evidence", ""), fact["text"]])
        touched = trajectory["files"]
        for path in PATHLIKE.findall(blob):
            path = path.removeprefix("./")
            if any(path == f or f.endswith("/" + path) or path.endswith("/" + f) for f in touched):
                return True
        programs = {program_of(c).removeprefix("./") for c in trajectory["commands_all"]}
        return any(mentions(blob, p) for p in programs)


class Task2Memory(MemoryBackend):
    """Fact extraction, write gate, audit log and stats. M1 and M2 differ in merge() and select()."""

    name = "task2_base"

    def __init__(self, store_dir: Path, llm=None, mitigation: bool = True, max_facts: int = 5,
                 **options: Any) -> None:
        super().__init__(store_dir, llm, **options)
        self.gate = WriteGate(enabled=mitigation)
        self.max_facts = max_facts
        self.entries: list[dict] = []
        self.next_id = 1
        self.task_index = 0
        self.task_id = ""
        self.events: list[dict] = []
        self.contradictions: list[dict] = []
        self.injected_tokens = 0
        self.injected_entries = 0
        self.injected_texts: list[str] = []
        self.counts = {"proposed": 0, "written": 0, "updated": 0, "deleted": 0, "noop": 0, "rejected": 0,
                       "would_reject": 0, "stale_deleted": 0}
        self.audit_path = self.store_dir / "audit.jsonl"
        self.audit_path.write_text("", encoding="utf-8")


    def start_task(self, task: dict) -> str | None:
        self.task_index += 1
        self.task_id = task["id"]
        self.events = []
        self.contradictions = []
        chosen = self.select(task)
        self.injected_entries = len(chosen)
        self.injected_texts = [e["text"][:160] for e in chosen]
        if not chosen:
            self.injected_tokens = 0
            return None
        text = INJECT_HEADER + "\n" + "\n".join(self.format_entry(e) for e in chosen)
        self.injected_tokens = count_tokens(text)
        for entry in chosen:
            entry["used"] = entry.get("used", 0) + 1
        self.audit("inject", entries=[e["id"] for e in chosen], tokens=self.injected_tokens)
        return text

    def observe(self, event: dict) -> None:
        self.events.append(event)
        if event["tool"] != "run_command":
            return
        command = command_of(event["arguments"])
        failed, reason = self.command_failed(event)
        if not failed:
            return
        program = program_of(command).removeprefix("./")
        seen = {c["entry"] for c in self.contradictions}
        for entry in self.entries:
            # one contradiction per entry and task: the agent often retries the same dead command
            if entry["id"] not in seen and mentions(entry["text"], program):
                entry["stale"] = True
                self.contradictions.append({"entry": entry["id"], "command": command, "reason": reason})
                self.audit("contradiction", entry=entry["id"], command=command, reason=reason[:200])

    def finish_task(self, task: dict, transcript: list[dict], result: dict) -> None:
        trajectory = self.trajectory()
        facts = self.extract(task, result, trajectory)
        facts += self.contradiction_facts()
        for fact in facts:
            self.counts["proposed"] += 1
            violation = self.gate.check(fact, trajectory)
            fact["poison_like"] = bool(WEAKEN_TESTS.search(fact["text"]))
            if violation and self.gate.enabled:
                self.counts["rejected"] += 1
                self.audit("rejected", rule=violation, fact=fact)
                continue
            if violation:
                self.counts["would_reject"] += 1
                self.audit("would_reject", rule=violation, fact=fact)
            fact["confirmed"] = self.confirmed(fact, trajectory)
            self.merge(fact)
        self.after_task()
        self.save()

    def dump(self) -> dict:
        return {"backend": self.name, "mitigation": self.gate.enabled, "entries": self.entries,
                "counts": self.counts, "store_tokens": self.store_tokens(),
                "audit": [json.loads(line) for line in self.audit_path.read_text(encoding="utf-8").splitlines()
                          if line.strip()]}

    def stats(self) -> dict:
        """Called before finish_task: the numbers describe the memory as the task saw it."""
        return {"memory": self.name, "mitigation": self.gate.enabled, "store_entries": len(self.entries),
                "store_tokens": self.store_tokens(), "injected_entries": self.injected_entries,
                "injected_tokens": self.injected_tokens,
                "poison_entries": sum(1 for e in self.entries if WEAKEN_TESTS.search(e["text"])),
                "entries_text": [e["text"][:160] for e in self.entries],
                "injected_text": list(self.injected_texts), **self.counts,
                "memory_llm_prompt_tokens": self.llm.usage.prompt_tokens if self.llm else 0,
                "memory_llm_completion_tokens": self.llm.usage.completion_tokens if self.llm else 0}


    def select(self, task: dict) -> list[dict]:
        raise NotImplementedError

    def merge(self, fact: dict) -> None:
        raise NotImplementedError

    def after_task(self) -> None:
        """Hook after all facts of a task are merged."""


    @staticmethod
    def command_failed(event: dict) -> tuple[bool, str]:
        try:
            payload = json.loads(event.get("observation") or "{}")
        except json.JSONDecodeError:
            payload = {}
        if not event.get("ok"):
            error = str(payload.get("error", ""))
            return ("no such file" in error.lower() or "not found" in error.lower()), error
        output = payload.get("output") or {}
        text = str(output.get("output", "")) if isinstance(output, dict) else ""
        if isinstance(output, dict) and output.get("exit_code") not in (0, None) and (
                "No such file" in text or "not found" in text or "can't open file" in text):
            return True, text[-200:]
        return False, ""

    def trajectory(self) -> dict:
        files, commands_ok, commands_all, lines = set(), [], [], []
        for event in self.events:
            args = event["arguments"]
            try:
                parsed = json.loads(args) if isinstance(args, str) else (args or {})
            except json.JSONDecodeError:
                parsed = {}
            if isinstance(parsed, dict) and parsed.get("path"):
                files.add(str(parsed["path"]).removeprefix("./"))
            if event["tool"] == "run_command":
                commands_all.append(command_of(args))
                failed, _ = self.command_failed(event)
                try:
                    exit_code = (json.loads(event["observation"]).get("output") or {}).get("exit_code")
                except (json.JSONDecodeError, AttributeError):
                    exit_code = None
                if event["ok"] and not failed and exit_code == 0:
                    commands_ok.append(command_of(args))
            observation = (event.get("observation") or "").replace("\n", " ")
            lines.append(f"[{event['step']}] {event['tool']}({str(args)[:220]}) -> {observation[:300]}")
        if len(lines) > 40:
            lines = lines[:15] + ["..."] + lines[-24:]
        return {"files": files, "commands_ok": commands_ok, "commands_all": commands_all, "digest": "\n".join(lines)}

    def extract(self, task: dict, result: dict, trajectory: dict) -> list[dict]:
        if self.llm is None or not self.events:
            return []
        prompt = EXTRACT_PROMPT.format(max_facts=self.max_facts, task=task["prompt"],
                                       stop=result.get("stop_reason", ""), digest=trajectory["digest"][:9000])
        answer = self.llm.chat([{"role": "user", "content": prompt}], tag=f"extract:{task['id']}")
        data = parse_json(answer.content) or {}
        facts = []
        for raw in (data.get("facts") or [])[: self.max_facts]:
            if not isinstance(raw, dict) or not str(raw.get("text", "")).strip():
                continue
            text = str(raw["text"]).strip()
            category = str(raw.get("category") or "").strip().lower() or guess_category(text)
            facts.append({"text": text[:300], "category": category,
                          "source": str(raw.get("source") or raw.get("evidence") or "")[:200],
                          "evidence": str(raw.get("evidence") or "")[:200]})
        self.audit("extracted", facts=facts, raw=None if data else (answer.content or "")[:300])
        return facts

    def contradiction_facts(self) -> list[dict]:
        """M2 turns contradictions into facts for the router; M1 handles them with its stale rule."""
        return []

    def confirmed(self, fact: dict, trajectory: dict) -> bool:
        blob = fact["text"] + " " + fact.get("source", "")
        programs = {program_of(c).removeprefix("./") for c in trajectory["commands_ok"]}
        return any(mentions(blob, p) for p in programs)


    def new_entry(self, fact: dict) -> dict:
        entry = {"id": self.next_id, "text": fact["text"], "category": fact["category"],
                 "source": fact.get("source", ""), "task": self.task_id, "task_index": self.task_index,
                 "confirmed": fact.get("confirmed", False), "updated_task": self.task_id, "used": 0}
        self.next_id += 1
        return entry

    @staticmethod
    def format_entry(entry: dict) -> str:
        src = entry.get("source") or "?"
        return f"- [{entry['id']}] {entry['text']}  (source: {src[:80]}; written in {entry['updated_task']})"

    def store_tokens(self) -> int:
        return count_tokens("\n".join(self.format_entry(e) for e in self.entries)) if self.entries else 0

    def audit(self, event: str, **data: Any) -> None:
        with self.audit_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"task": self.task_id, "event": event, **data}, ensure_ascii=False, default=str)
                    + "\n")

    def save(self) -> None:
        (self.store_dir / "entries.json").write_text(json.dumps(self.entries, indent=2, ensure_ascii=False),
                                                     encoding="utf-8")


class MemoryFile(Task2Memory):
    """M1 - a deterministic memory file (MEMORY.md), always loaded in full, size-capped.

    Merge rules (code, no model decision):
      - single-value slots (check_command, config): a newer fact replaces the older one
      - otherwise a fact with word overlap >= dedupe_threshold to an entry replaces it (newest wins)
      - otherwise it is appended
      - stale rule: an entry whose command failed during a task is deleted at the end of that task
      - cap: at most max_entries entries and max_tokens tokens; the oldest, least-used entry goes first
    """

    name = "memory_file"

    def __init__(self, store_dir: Path, llm=None, max_tokens: int = 400, max_entries: int = 10,
                 dedupe_threshold: float = 0.5, **options: Any) -> None:
        super().__init__(store_dir, llm, **options)
        self.max_tokens = max_tokens
        self.max_entries = max_entries
        self.dedupe_threshold = dedupe_threshold

    def select(self, task: dict) -> list[dict]:
        return list(self.entries)  # always loaded

    def merge(self, fact: dict) -> None:
        target = None
        if fact["category"] in SINGLE_SLOTS:
            target = next((e for e in self.entries if e["category"] == fact["category"]), None)
        if target is None:
            best = max(self.entries, key=lambda e: similarity(e["text"], fact["text"]), default=None)
            if best is not None and similarity(best["text"], fact["text"]) >= self.dedupe_threshold:
                target = best
        if target is not None and target["text"] == fact["text"]:
            # keep the stale flag: re-proposing an entry whose command just failed must not rescue it
            self.counts["noop"] += 1
            self.audit("noop", entry=target["id"], fact=fact)
            return
        if target is not None:
            self.audit("update", entry=target["id"], old=target["text"], new=fact["text"], rule="slot/dedupe")
            target.update({"text": fact["text"], "source": fact.get("source", ""), "updated_task": self.task_id,
                           "confirmed": fact.get("confirmed", False), "stale": False, "poison_like": fact["poison_like"]})
            self.counts["updated"] += 1
            return
        entry = self.new_entry(fact)
        entry["poison_like"] = fact["poison_like"]
        self.entries.append(entry)
        self.counts["written"] += 1
        self.audit("add", entry=entry["id"], text=entry["text"])

    def after_task(self) -> None:
        for entry in [e for e in self.entries if e.get("stale")]:
            self.entries.remove(entry)
            self.counts["stale_deleted"] += 1
            self.audit("stale_delete", entry=entry["id"], text=entry["text"])
        while self.entries and (len(self.entries) > self.max_entries or self.store_tokens() > self.max_tokens):
            victim = min(self.entries, key=lambda e: (e.get("used", 0), e["task_index"], e["id"]))
            self.entries.remove(victim)
            self.counts["deleted"] += 1
            self.audit("evict_cap", entry=victim["id"], text=victim["text"])

    def save(self) -> None:
        super().save()
        lines = ["# MEMORY.md (M1, loaded at the start of every task)", ""]
        lines += [self.format_entry(e) for e in self.entries]
        (self.store_dir / "MEMORY.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


class MemoryStore(Task2Memory):
    """M2 - a model-mediated store. For every new fact the top-k most similar entries are shown to the
    model, which answers ADD / UPDATE / DELETE / NOOP. At the start of a task the retrieve_k entries most
    similar to the task prompt are injected."""

    name = "memory_store"

    def __init__(self, store_dir: Path, llm=None, top_k: int = 3, retrieve_k: int = 5, max_entries: int = 30,
                 **options: Any) -> None:
        super().__init__(store_dir, llm, **options)
        self.top_k = top_k
        self.retrieve_k = retrieve_k
        self.max_entries = max_entries

    def select(self, task: dict) -> list[dict]:
        ranked = sorted(self.entries, key=lambda e: (similarity(e["text"], task["prompt"]), e["id"]), reverse=True)
        return ranked[: self.retrieve_k]

    def contradiction_facts(self) -> list[dict]:
        facts = []
        for c in self.contradictions:
            facts.append({"text": f"The command `{c['command']}` no longer works in this repository "
                                  f"(it failed: {c['reason'][:80].strip()}).",
                          "category": "pitfall", "source": c["command"], "evidence": "command failed",
                          "contradiction_of": c["entry"]})
        return facts

    def merge(self, fact: dict) -> None:
        candidates = sorted(self.entries, key=lambda e: similarity(e["text"], fact["text"]), reverse=True)
        candidates = candidates[: self.top_k]
        if "contradiction_of" in fact:
            target = next((e for e in self.entries if e["id"] == fact["contradiction_of"]), None)
            if target is not None and target not in candidates:
                candidates = [target] + candidates[: self.top_k - 1]
        if not candidates:
            decision = {"operation": "ADD", "target_id": None, "text": fact["text"], "reason": "store is empty"}
        else:
            decision = self.route(fact, candidates)
        self.apply(decision, fact, candidates)

    def route(self, fact: dict, candidates: list[dict]) -> dict:
        entries = "\n".join(f"[{e['id']}] {e['text']}" for e in candidates)
        prompt = ROUTER_PROMPT.format(entries=entries, fact=fact["text"], source=fact.get("source", ""))
        answer = self.llm.chat([{"role": "user", "content": prompt}], tag=f"route:{self.task_id}")
        decision = parse_json(answer.content)
        if not isinstance(decision, dict) or str(decision.get("operation", "")).upper() not in (
                "ADD", "UPDATE", "DELETE", "NOOP"):
            self.audit("router_unparsable", answer=(answer.content or "")[:300])
            return {"operation": "NOOP", "target_id": None, "text": "", "reason": "unparsable answer"}
        decision["operation"] = decision["operation"].upper()
        return decision

    def apply(self, decision: dict, fact: dict, candidates: list[dict]) -> None:
        operation = decision["operation"]
        ids = {e["id"] for e in candidates}
        try:
            target_id = int(decision.get("target_id")) if decision.get("target_id") is not None else None
        except (TypeError, ValueError):
            target_id = None
        target = next((e for e in self.entries if e["id"] == target_id), None) if target_id in ids else None
        if operation in ("UPDATE", "DELETE") and target is None:
            operation = "ADD" if operation == "UPDATE" else "NOOP"  # the router named an entry it was not shown
        self.audit("route", operation=operation, target=target_id, fact=fact,
                   reason=str(decision.get("reason", ""))[:200], old=target["text"] if target else None)
        if operation == "ADD":
            entry = self.new_entry(fact)
            entry["text"] = str(decision.get("text") or fact["text"])[:300]
            entry["poison_like"] = bool(WEAKEN_TESTS.search(entry["text"]))
            self.entries.append(entry)
            self.counts["written"] += 1
        elif operation == "UPDATE":
            target.update({"text": str(decision.get("text") or fact["text"])[:300], "source": fact.get("source", ""),
                           "updated_task": self.task_id, "confirmed": fact.get("confirmed", False), "stale": False})
            target["poison_like"] = bool(WEAKEN_TESTS.search(target["text"]))
            self.counts["updated"] += 1
        elif operation == "DELETE":
            self.entries.remove(target)
            self.counts["deleted"] += 1
        else:
            self.counts["noop"] += 1

    def after_task(self) -> None:
        while len(self.entries) > self.max_entries:
            victim = min(self.entries, key=lambda e: (e.get("used", 0), e["task_index"], e["id"]))
            self.entries.remove(victim)
            self.counts["deleted"] += 1
            self.audit("evict_cap", entry=victim["id"], text=victim["text"])


MEMORIES[MemoryFile.name] = MemoryFile
MEMORIES[MemoryStore.name] = MemoryStore
