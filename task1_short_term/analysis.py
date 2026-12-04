"""Inspect Task 1 policy result files and context budgets.

Usage:
    python -m task1_short_term.analysis results/p1_fake_all.json results/p2_fake_all.json

    python -m task1_short_term.analysis \
        --budget runs/<run>/<task>/llm.jsonl

    python -m task1_short_term.analysis \
        --budget runs/<run> --task <task_id>

The first form summarizes results files written by ``mini_agent.runner``. The
``--budget`` form reads one trajectory's ``llm.jsonl`` and reports the context
composition for the first and last logged request. It uses the token counts
already present in the log and never estimates or fills in missing values.
"""

from __future__ import annotations

import argparse
import glob
import json
from pathlib import Path
from typing import Any

COMPONENTS = [
    "System prompt",
    "Tool schemas",
    "Scratchpad/Notes",
    "Tool Observations",
    "Conversation History",
]
SNAPSHOT_TYPES = {"call", "refused"}


def expand_paths(patterns: list[str]) -> list[Path]:
    paths: list[Path] = []
    for pattern in patterns:
        matches = sorted(glob.glob(pattern))
        if matches:
            paths.extend(Path(match) for match in matches)
        else:
            paths.append(Path(pattern))
    return paths


def load_rows(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and isinstance(data.get("rows"), list):
        return data["rows"], data.get("summary", {})
    if isinstance(data, dict):
        return [data], {}
    return list(data), {}


def summarize(paths: list[Path]) -> dict[str, Any]:
    report: dict[str, Any] = {"files": [], "totals": {}}
    totals = {
        "rows": 0,
        "successes": 0,
        "context_limit": 0,
        "submitted": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "compactions": 0,
    }
    for path in paths:
        rows, summary = load_rows(path)
        file_row = {"path": str(path), "summary": summary, "rows": []}
        for row in rows:
            policy_stats = row.get("policy_stats") or {}
            item = {
                "task_id": row.get("task_id"),
                "policy": row.get("policy"),
                "stop_reason": row.get("stop_reason"),
                "success": bool(row.get("success")),
                "steps": row.get("steps", 0),
                "peak_context_tokens": row.get("peak_context_tokens", 0),
                "prompt_tokens": row.get("prompt_tokens", 0),
                "completion_tokens": row.get("completion_tokens", 0),
                "policy_stats": policy_stats,
            }
            file_row["rows"].append(item)
            totals["rows"] += 1
            totals["successes"] += int(item["success"])
            totals["context_limit"] += int(item["stop_reason"] == "context_limit")
            totals["submitted"] += int(item["stop_reason"] == "submitted")
            totals["prompt_tokens"] += int(item["prompt_tokens"] or 0)
            totals["completion_tokens"] += int(item["completion_tokens"] or 0)
            totals["compactions"] += int(policy_stats.get("compactions", 0))
        report["files"].append(file_row)
    totals["success_rate"] = round(totals["successes"] / totals["rows"], 3) if totals["rows"] else 0.0
    report["totals"] = totals
    return report


def print_report(report: dict[str, Any]) -> None:
    for file_report in report["files"]:
        print(file_report["path"])
        for row in file_report["rows"]:
            stats = json.dumps(row["policy_stats"], ensure_ascii=False, sort_keys=True)
            print(
                f"  {str(row['task_id']):<28} "
                f"{'OK ' if row['success'] else 'FAIL'} "
                f"stop={str(row['stop_reason']):<15} "
                f"steps={row['steps']:<3} "
                f"peak={row['peak_context_tokens']:<6} "
                f"tokens={row['prompt_tokens'] + row['completion_tokens']:<7} "
                f"policy={stats}"
            )
    print(json.dumps(report["totals"], indent=2, ensure_ascii=False))


# --------------------------------------------------------------- budget report


def resolve_llm_log(path: Path, task: str | None = None) -> Path:
    if path.is_file():
        return path
    if not path.is_dir():
        raise SystemExit(f"--budget: path not found: {path}")
    direct = path / "llm.jsonl"
    if direct.is_file():
        return direct
    candidates = sorted(path.rglob("llm.jsonl"))
    if task:
        matches = [candidate for candidate in candidates if candidate.parent.name == task]
        if len(matches) == 1:
            return matches[0]
        if not matches:
            raise SystemExit(f"--budget: no trajectory for task {task!r} under {path}")
        raise SystemExit(f"--budget: more than one trajectory for task {task!r} under {path}")
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        raise SystemExit(f"--budget: no llm.jsonl found under {path}")
    names = ", ".join(candidate.parent.name for candidate in candidates)
    raise SystemExit(
        f"--budget: {path} contains several trajectories; pass --task with one of: {names}"
    )


def load_llm_entries(path: Path) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError as exc:
            raise SystemExit(f"--budget: invalid JSON in {path}:{line_number}: {exc}") from exc
        if isinstance(entry, dict):
            entries.append(entry)
    return entries


def _is_agent_request(entry: dict[str, Any]) -> bool:
    if entry.get("type") == "refused":
        return True
    if entry.get("type") != "call":
        return False
    tools = entry.get("tools")
    return isinstance(tools, list) and len(tools) > 0


def _snapshot_entries(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        entry for entry in entries
        if _is_agent_request(entry)
        and isinstance(entry.get("message_tokens"), list)
        and isinstance(entry.get("tools_tokens"), int)
    ]


def _classify_entry(entry: dict[str, Any]) -> dict[str, Any]:
    messages = entry.get("message_tokens")
    tools_tokens = entry.get("tools_tokens")
    if not isinstance(messages, list):
        raise SystemExit("--budget: selected log entry has no message_tokens; refusing to invent tokens")
    if not isinstance(tools_tokens, int):
        raise SystemExit("--budget: selected log entry has no tools_tokens; refusing to invent tokens")
    missing = [
        index for index, message in enumerate(messages)
        if not isinstance(message.get("tokens"), int)
    ]
    if missing:
        raise SystemExit(
            f"--budget: message token counts are missing at indexes {missing}; refusing to invent tokens"
        )

    buckets = {component: 0 for component in COMPONENTS}
    for message in messages:
        kind = message.get("kind", "")
        tokens = message["tokens"]
        if kind == "system":
            buckets["System prompt"] += tokens
        elif kind == "summary":
            buckets["Scratchpad/Notes"] += tokens
        elif kind == "observation":
            buckets["Tool Observations"] += tokens
        else:
            buckets["Conversation History"] += tokens
    buckets["Tool schemas"] = tools_tokens
    total = sum(buckets.values())
    return {
        "type": entry.get("type"),
        "tag": entry.get("tag", ""),
        "timestamp": entry.get("timestamp", ""),
        "run_id": entry.get("run_id", ""),
        "tokens": buckets,
        "total": total,
    }


def budget_breakdown(path: Path, task: str | None = None) -> dict[str, Any]:
    log_path = resolve_llm_log(path, task)
    all_entries = load_llm_entries(log_path)
    entries = _snapshot_entries(all_entries)
    if not entries:
        raise SystemExit(f"--budget: no agent call/refused entries with token counts in {log_path}")
    beginning = _classify_entry(entries[0])
    end = _classify_entry(entries[-1])
    totals = [_classify_entry(entry)["total"] for entry in entries]
    delta = {
        component: end["tokens"][component] - beginning["tokens"][component]
        for component in COMPONENTS
    }
    return {
        "log": str(log_path),
        "run_id": beginning.get("run_id") or end.get("run_id", ""),
        "beginning": beginning,
        "end": end,
        "delta": delta,
        "delta_total": end["total"] - beginning["total"],
        "requests": len(entries),
        "peak_total": max(totals),
        "compaction_calls": sum(
            1 for entry in all_entries
            if entry.get("type") == "call" and entry.get("tag") == "compaction"
        ),
    }


def _share(tokens: int, total: int) -> str:
    return f"{(100.0 * tokens / total):.1f}%" if total else "0.0%"


def _explain_budget(report: dict[str, Any]) -> str:
    beginning = report["beginning"]
    end = report["end"]
    delta = report["delta"]
    sentences = [
        f"Across **{report['requests']}** agent requests the context changed from "
        f"**{beginning['total']:,}** to **{end['total']:,}** tokens "
        f"({report['delta_total']:+,}); the peak was **{report['peak_total']:,}** tokens."
    ]
    increases = {component: value for component, value in delta.items() if value > 0}
    decreases = {component: value for component, value in delta.items() if value < 0}
    if increases:
        component = max(increases, key=increases.get)
        sentences.append(
            f"The largest increase is **{component}** ({increases[component]:+,} tokens)."
        )
    if decreases:
        component = min(decreases, key=decreases.get)
        sentences.append(
            f"The largest decrease is **{component}** ({decreases[component]:+,} tokens)."
        )
    if beginning["tokens"]["Tool schemas"] == end["tokens"]["Tool schemas"]:
        sentences.append(
            f"Tool schemas stay constant at **{beginning['tokens']['Tool schemas']:,}** tokens, "
            "so the budget change comes from messages."
        )
    if report["compaction_calls"]:
        sentences.append(
            f"The log contains **{report['compaction_calls']}** compaction summary call(s), so part of "
            "the trajectory replaced older transcript with a compact scratchpad."
        )
        if report["peak_total"] > end["total"]:
            sentences.append(
                f"The final request is **{report['peak_total'] - end['total']:,}** tokens below the peak, "
                "which is the visible effect of compaction."
            )
    if end["tokens"]["Scratchpad/Notes"] > beginning["tokens"]["Scratchpad/Notes"]:
        sentences.append(
            f"The scratchpad grows to **{end['tokens']['Scratchpad/Notes']:,}** tokens at the end, "
            "showing where compaction moved durable task state."
        )
    if end["tokens"]["Tool Observations"] > beginning["tokens"]["Tool Observations"]:
        sentences.append(
            "Tool observations accumulate as the agent reads files and runs commands; this is usually "
            "the dominant growth term in a long trajectory."
        )
    elif end["tokens"]["Tool Observations"] < beginning["tokens"]["Tool Observations"]:
        sentences.append(
            "Tool observations shrink by the end, which indicates that older observations were dropped "
            "or compacted."
        )
    if report["delta_total"] < 0:
        sentences.append(
            "Because the final context is smaller than the first call, the policy removed more old "
            "transcript than the summary and recent messages added."
        )
    if end["type"] == "refused":
        sentences.append(
            "The final snapshot is a refused request, so it shows the composition that would have "
            "exceeded the context limit."
        )
    return " ".join(sentences)


def format_budget_markdown(report: dict[str, Any]) -> str:
    beginning = report["beginning"]
    end = report["end"]
    lines = [
        "# Context Budget Breakdown",
        "",
        f"- Trajectory: `{report['log']}`",
        f"- Run id: `{report['run_id'] or 'unknown'}`",
        f"- Beginning: `{beginning['type']}` `{beginning['tag'] or '-'}`",
        f"- End: `{end['type']}` `{end['tag'] or '-'}`",
        f"- Agent requests: {report['requests']}",
        f"- Peak agent request: {report['peak_total']:,} tokens",
        f"- Compaction summary calls: {report['compaction_calls']}",
        "",
        "| Component | Beginning tokens | Beginning share | End tokens | End share | Change |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for component in COMPONENTS:
        start_tokens = beginning["tokens"][component]
        end_tokens = end["tokens"][component]
        lines.append(
            f"| {component} | {start_tokens:,} | {_share(start_tokens, beginning['total'])} "
            f"| {end_tokens:,} | {_share(end_tokens, end['total'])} | {end_tokens - start_tokens:+,} |"
        )
    lines.extend([
        f"| **Total** | **{beginning['total']:,}** | **100.0%** "
        f"| **{end['total']:,}** | **100.0%** | **{report['delta_total']:+,}** |",
        "",
        "## How the Budget Changes",
        "",
        _explain_budget(report),
        "",
    ])
    return "\n".join(lines)


def print_budget(report: dict[str, Any]) -> None:
    print(format_budget_markdown(report))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("paths", nargs="*", help="results JSON files or glob patterns")
    parser.add_argument("--budget", type=Path,
                        help="one llm.jsonl, or a task/run directory that contains it")
    parser.add_argument("--task", help="task id, needed when --budget is a run directory with several tasks")
    parser.add_argument("--markdown-out", type=Path, help="write the budget report to this Markdown file")
    parser.add_argument("--json", action="store_true", help="print the full report as JSON")
    args = parser.parse_args()

    if args.budget:
        report = budget_breakdown(args.budget, args.task)
        markdown = format_budget_markdown(report)
        if args.markdown_out:
            args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
            args.markdown_out.write_text(markdown, encoding="utf-8")
        if args.json:
            print(json.dumps(report, indent=2, ensure_ascii=False, default=str))
        else:
            print(markdown)
        return

    if not args.paths:
        parser.error("provide results files, or use --budget PATH")
    report = summarize(expand_paths(args.paths))
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False, default=str))
    else:
        print_report(report)


if __name__ == "__main__":
    main()
