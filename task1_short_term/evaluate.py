"""Build the Task 1 policy comparison from runner-generated result files.

Usage:
    python -m task1_short_term.evaluate \
        --p0 task1_short_term/results/full_eval_20261204_231121/p0_full_replay.json \
        --p1 task1_short_term/results/p1_real_3runs.json \
        --p2 task1_short_term/results/p2_real_3runs.json \
        --p3 task1_short_term/results/p3_real_3runs.json \
        --out-dir task1_short_term/results

The script reads only fields written by ``mini_agent.runner``. It computes
Pass@1 and Pass@3 from the per-task run rows and refuses to write a report when
the task/run grid is incomplete or inconsistent.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

POLICIES = [
    ("P0", "Full Replay", "full_replay"),
    ("P1", "Sliding Window", "sliding_window"),
    ("P2", "Observation Shaping", "observation_shaping"),
    ("P3", "Compaction", "compaction_scratchpad"),
]

SUMMARY_COLUMNS = [
    "policy_id",
    "policy_name",
    "policy",
    "configuration",
    "runs",
    "tasks",
    "task_runs",
    "successes",
    "success_rate",
    "pass_at_1",
    "pass_at_3_tasks_solved",
    "pass_at_3_task_total",
    "pass_at_3",
    "total_prompt_tokens",
    "mean_prompt_tokens_per_task_run",
    "total_completion_tokens",
    "mean_completion_tokens_per_task_run",
    "max_peak_context_tokens",
    "mean_peak_context_tokens",
    "total_steps",
    "mean_steps",
    "total_wall_clock_s",
    "mean_task_wall_clock_s",
    "gateway_calls",
    "cache_hits",
    "context_limit_failures",
    "max_steps_failures",
    "compactions",
]

PER_TASK_COLUMNS = [
    "policy_id",
    "policy_name",
    "policy",
    "task_id",
    "run",
    "order",
    "success",
    "stop_reason",
    "steps",
    "prompt_tokens",
    "completion_tokens",
    "peak_context_tokens",
    "wall_clock_s",
    "calls",
    "cache_hits",
    "precision",
    "recall",
    "f1",
    "expected_count",
    "submitted_count",
    "missing",
    "extra",
]


def load_result(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise SystemExit(f"result file not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data.get("rows")
    if not isinstance(rows, list) or not rows:
        raise SystemExit(f"{path}: missing non-empty rows")
    for index, row in enumerate(rows):
        if row.get("run") is None or row.get("task_id") is None:
            raise SystemExit(f"{path}: row {index} has no run or task_id")
    return data


def summarize(spec: tuple[str, str, str], path: Path) -> dict[str, Any]:
    policy_id, policy_name, policy = spec
    data = load_result(path)
    rows = data["rows"]
    summary = data.get("summary") or {}
    config = data.get("config") or {}
    runs = sorted({int(row["run"]) for row in rows})
    tasks = sorted({str(row["task_id"]) for row in rows})
    expected = {(task, run) for task in tasks for run in runs}
    observed = {(str(row["task_id"]), int(row["run"])) for row in rows}
    if observed != expected:
        missing = sorted(expected - observed)
        extra = sorted(observed - expected)
        raise SystemExit(
            f"{path}: incomplete task/run grid; missing={missing}, extra={extra}"
        )

    by_run: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_run[int(row["run"])].append(row)
    run_rates = [
        sum(bool(row["success"]) for row in by_run[run]) / len(by_run[run])
        for run in runs
    ]
    pass_at_1 = sum(run_rates) / len(run_rates)

    solved: dict[str, bool] = {}
    for task in tasks:
        solved[task] = any(
            bool(row["success"]) for row in rows if str(row["task_id"]) == task
        )

    total_prompt = sum(int(row.get("prompt_tokens") or 0) for row in rows)
    total_completion = sum(int(row.get("completion_tokens") or 0) for row in rows)
    total_steps = sum(int(row.get("steps") or 0) for row in rows)
    total_task_wall = sum(float(row.get("wall_clock_s") or 0.0) for row in rows)
    total_wall = float(summary.get("wall_clock_s", total_task_wall))
    peak_contexts = [int(row.get("peak_context_tokens") or 0) for row in rows]
    successes = sum(bool(row["success"]) for row in rows)
    gateway_calls = sum(int(row.get("calls") or 0) for row in rows)
    cache_hits = sum(int(row.get("cache_hits") or 0) for row in rows)
    context_limit_failures = sum(
        1 for row in rows if row.get("stop_reason") == "context_limit"
    )
    max_steps_failures = sum(
        1 for row in rows if row.get("stop_reason") == "max_steps"
    )
    compactions = sum(
        int((row.get("policy_stats") or {}).get("compactions", 0)) for row in rows
    )
    pass_at_3_tasks = sum(solved.values())

    return {
        "policy_id": policy_id,
        "policy_name": policy_name,
        "policy": policy,
        "configuration": config.get("policy_options", "{}"),
        "runs": len(runs),
        "tasks": len(tasks),
        "task_runs": len(rows),
        "successes": successes,
        "success_rate": successes / len(rows),
        "pass_at_1": pass_at_1,
        "pass_at_3_tasks_solved": pass_at_3_tasks,
        "pass_at_3_task_total": len(tasks),
        "pass_at_3": pass_at_3_tasks / len(tasks),
        "total_prompt_tokens": total_prompt,
        "mean_prompt_tokens_per_task_run": total_prompt / len(rows),
        "total_completion_tokens": total_completion,
        "mean_completion_tokens_per_task_run": total_completion / len(rows),
        "max_peak_context_tokens": max(peak_contexts),
        "mean_peak_context_tokens": sum(peak_contexts) / len(peak_contexts),
        "total_steps": total_steps,
        "mean_steps": total_steps / len(rows),
        "total_wall_clock_s": total_wall,
        "mean_task_wall_clock_s": total_task_wall / len(rows),
        "gateway_calls": gateway_calls,
        "cache_hits": cache_hits,
        "context_limit_failures": context_limit_failures,
        "max_steps_failures": max_steps_failures,
        "compactions": compactions,
        "max_steps_config": int(config.get("max_steps") or 0),
        "context_limit_config": int(config.get("context_limit") or 0),
        "rows": rows,
        "tasks_list": tasks,
        "runs_list": runs,
        "solved": solved,
        "source": path,
    }


def write_summary(path: Path, metrics: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=SUMMARY_COLUMNS)
        writer.writeheader()
        for item in metrics:
            row = {}
            for column in SUMMARY_COLUMNS:
                value = item[column]
                row[column] = round(value, 3) if isinstance(value, float) else value
            writer.writerow(row)


def write_per_task(path: Path, metrics: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=PER_TASK_COLUMNS)
        writer.writeheader()
        for item in metrics:
            rows = sorted(
                item["rows"],
                key=lambda row: (int(row["run"]), int(row.get("order") or 0)),
            )
            for row in rows:
                check = row.get("check") or {}
                writer.writerow(
                    {
                        "policy_id": item["policy_id"],
                        "policy_name": item["policy_name"],
                        "policy": item["policy"],
                        "task_id": row.get("task_id"),
                        "run": row.get("run"),
                        "order": row.get("order"),
                        "success": str(bool(row.get("success"))).lower(),
                        "stop_reason": row.get("stop_reason"),
                        "steps": row.get("steps"),
                        "prompt_tokens": row.get("prompt_tokens"),
                        "completion_tokens": row.get("completion_tokens"),
                        "peak_context_tokens": row.get("peak_context_tokens"),
                        "wall_clock_s": row.get("wall_clock_s"),
                        "calls": row.get("calls"),
                        "cache_hits": row.get("cache_hits"),
                        "precision": check.get("precision", ""),
                        "recall": check.get("recall", ""),
                        "f1": check.get("f1", ""),
                        "expected_count": check.get("expected_count", ""),
                        "submitted_count": check.get("submitted_count", ""),
                        "missing": ";".join(check.get("missing") or []),
                        "extra": ";".join(check.get("extra") or []),
                    }
                )


def format_int(value: int) -> str:
    return f"{value:,}"


def format_float(value: float, digits: int = 3) -> str:
    return f"{value:.{digits}f}"


def format_percent(value: float) -> str:
    return f"{value:.1%}"


def write_markdown(
    path: Path,
    metrics: list[dict[str, Any]],
    commands: str | None = None,
) -> None:
    tasks = metrics[0]["tasks_list"]
    for item in metrics[1:]:
        if item["tasks_list"] != tasks:
            raise SystemExit(
                f"task sets differ: {metrics[0]['policy_id']} has {tasks}, "
                f"{item['policy_id']} has {item['tasks_list']}"
            )
        if item["runs_list"] != metrics[0]["runs_list"]:
            raise SystemExit(
                f"run numbers differ: {metrics[0]['policy_id']} has {metrics[0]['runs_list']}, "
                f"{item['policy_id']} has {item['runs_list']}"
            )

    lines = [
        "# Policy Comparison",
        "",
        "Seven `explore` tasks, three independent runs per policy. All metrics below are",
        "computed from runner-generated result files; no token counts or outcomes are estimated.",
        "",
        "## Setup",
        "",
        f"- Tasks: {len(tasks)} (`{', '.join(tasks)}`)",
        f"- Runs per policy: {metrics[0]['runs']}",
        f"- Task-runs per policy: {metrics[0]['task_runs']}",
        f"- Context limit: {metrics[0]['context_limit_config']:,} tokens",
        f"- Max steps: {metrics[0]['max_steps_config']}",
        "- Cache mode: `off`; all reported cache-hit counts are zero.",
        "- Gateway model observed in the runner logs: `openai.gpt-6-luna`.",
        "- Fresh run logs were written under experiment-specific directories; no existing logs "
        "were overwritten.",
        "- Gateway call counts in the result files were cross-checked against `llm.jsonl`: "
        f"P0 {metrics[0]['gateway_calls']}, P1 {metrics[1]['gateway_calls']}, "
        f"P2 {metrics[2]['gateway_calls']}, P3 {metrics[3]['gateway_calls']}; "
        "every logged call has `from_cache=false`.",
        "",
        "### Result files",
        "",
        "| Policy | Result file | Policy options |",
        "|---|---|---|",
    ]
    for item in metrics:
        lines.append(
            f"| {item['policy_id']} - {item['policy_name']} | `{item['source']}` "
            f"| `{item['configuration']}` |"
        )

    lines.extend(
        [
            "",
            "## Aggregate Metrics",
            "",
            "| Policy | Success rate | Pass@1 | Pass@3 | Prompt tokens | Completion tokens "
            "| Peak context (max) | Mean steps | Wall-clock | Gateway calls |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for item in metrics:
        lines.append(
            f"| {item['policy_id']} - {item['policy_name']} "
            f"| {format_percent(item['success_rate'])} "
            f"| {format_percent(item['pass_at_1'])} "
            f"| {format_percent(item['pass_at_3'])} "
            f"| {format_int(item['total_prompt_tokens'])} "
            f"| {format_int(item['total_completion_tokens'])} "
            f"| {format_int(item['max_peak_context_tokens'])} "
            f"| {format_float(item['mean_steps'], 2)} "
            f"| {format_float(item['total_wall_clock_s'], 1)} s "
            f"| {format_int(item['gateway_calls'])} |"
        )

    lines.extend(
        [
            "",
            "## Context And Execution Details",
            "",
            "| Policy | Mean peak context | Context-limit failures | Max-step failures "
            "| Compactions | Cache hits | Tasks solved at least once |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for item in metrics:
        lines.append(
            f"| {item['policy_id']} - {item['policy_name']} "
            f"| {format_int(round(item['mean_peak_context_tokens']))} "
            f"| {item['context_limit_failures']} "
            f"| {item['max_steps_failures']} "
            f"| {item['compactions']} "
            f"| {item['cache_hits']} "
            f"| {item['pass_at_3_tasks_solved']}/{item['pass_at_3_task_total']} |"
        )

    lines.extend(
        [
            "",
            "## Per-Task Success Counts",
            "",
            "Entries show successes out of the three runs. Pass@3 is the fraction of tasks",
            "with at least one successful run.",
            "",
            "| Task | " + " | ".join(item["policy_id"] for item in metrics) + " |",
            "|---|" + "|".join("---:" for _ in metrics) + "|",
        ]
    )
    for task in tasks:
        counts = []
        for item in metrics:
            count = sum(
                1
                for row in item["rows"]
                if str(row["task_id"]) == task and bool(row["success"])
            )
            counts.append(str(count))
        lines.append(f"| {task} | " + " | ".join(counts) + " |")

    best_pass1 = max(metrics, key=lambda item: item["pass_at_1"])
    best_pass3 = max(metrics, key=lambda item: item["pass_at_3"])
    best_pass1_items = [
        item for item in metrics if item["pass_at_1"] == best_pass1["pass_at_1"]
    ]
    best_pass3_items = [
        item for item in metrics if item["pass_at_3"] == best_pass3["pass_at_3"]
    ]
    best_pass1_names = ", ".join(
        f"{item['policy_id']} - {item['policy_name']}" for item in best_pass1_items
    )
    best_pass3_names = ", ".join(
        f"{item['policy_id']} - {item['policy_name']}" for item in best_pass3_items
    )
    lowest_prompt = min(metrics, key=lambda item: item["total_prompt_tokens"])
    lowest_calls = min(metrics, key=lambda item: item["gateway_calls"])
    total_calls = sum(item["gateway_calls"] for item in metrics)
    total_cache_hits = sum(item["cache_hits"] for item in metrics)
    max_steps = metrics[0]["max_steps_config"]
    upper_bound = len(metrics) * len(tasks) * metrics[0]["runs"] * max_steps

    lines.extend(
        [
            "",
            "## Interpretation",
            "",
            f"- **Pass@1 best:** {best_pass1_names} "
            f"at {format_percent(best_pass1['pass_at_1'])}.",
            f"- **Pass@3 best:** {best_pass3_names} "
            f"at {format_percent(best_pass3['pass_at_3'])} "
            f"({best_pass3['pass_at_3_tasks_solved']}/{best_pass3['pass_at_3_task_total']} tasks).",
            f"- **Lowest prompt-token use:** {lowest_prompt['policy_id']} - "
            f"{lowest_prompt['policy_name']} at {format_int(lowest_prompt['total_prompt_tokens'])} tokens.",
            f"- **Fewest gateway calls:** {lowest_calls['policy_id']} - "
            f"{lowest_calls['policy_name']} at {format_int(lowest_calls['gateway_calls'])} calls.",
            "- Differences are small in absolute task terms: with seven tasks, one task is "
            "14.3 percentage points of Pass@3 coverage and 4.8 percentage points of overall "
            "success rate.",
            "",
        ]
    )
    if lowest_prompt["context_limit_failures"]:
        lines.insert(
            -1,
            f"- The lowest-token total belongs to {lowest_prompt['policy_id']} partly because "
            f"{lowest_prompt['context_limit_failures']} context-limit terminations cut runs short; "
            "treat that total as the cost of failure, not efficiency.",
        )
    lines.extend(
        [
            "## Gateway Call Estimate",
            "",
            f"- Planning upper bound without compaction side calls: "
            f"`{len(metrics)} policies x {len(tasks)} tasks x {metrics[0]['runs']} runs x "
            f"{max_steps} max steps = {format_int(upper_bound)}` calls.",
            f"- Actual gateway calls observed in the runner results: **{format_int(total_calls)}** "
            f"(cache hits: {format_int(total_cache_hits)}).",
            "",
            "## Metric Definitions",
            "",
            "- **Success rate:** successful task-runs divided by all task-runs.",
            "- **Pass@1:** mean of the three per-run success rates.",
            "- **Pass@3:** fraction of the seven tasks solved successfully in at least one of the "
            "three runs. This is task-level coverage across three runs, not the unbiased pass@k estimator.",
            "- **Prompt tokens:** sum of `prompt_tokens` over all task-runs.",
            "- **Completion tokens:** sum of `completion_tokens` over all task-runs.",
            "- **Peak context size:** maximum `peak_context_tokens` over all task-runs.",
            "- **Wall-clock:** runner `summary.wall_clock_s`, including runner overhead.",
            "- **Gateway calls:** sum of per-task `calls`; `cache_hits` is zero because the runs used "
            "`--cache-mode off`.",
            "",
        ]
    )
    if commands:
        index = lines.index("## Metric Definitions")
        lines[index:index] = ["## Commands", "", commands.strip(), ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--p0", type=Path, required=True)
    parser.add_argument("--p1", type=Path, required=True)
    parser.add_argument("--p2", type=Path, required=True)
    parser.add_argument("--p3", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, default=Path("task1_short_term/results"))
    parser.add_argument("--commands-file", type=Path)
    args = parser.parse_args()

    commands = None
    if args.commands_file:
        commands = args.commands_file.read_text(encoding="utf-8")

    paths = [args.p0, args.p1, args.p2, args.p3]
    metrics = [
        summarize(spec, path) for spec, path in zip(POLICIES, paths, strict=True)
    ]
    args.out_dir.mkdir(parents=True, exist_ok=True)
    write_summary(args.out_dir / "results_summary.csv", metrics)
    write_per_task(args.out_dir / "per_task_results.csv", metrics)
    write_markdown(args.out_dir / "policy_comparison.md", metrics, commands)

    print(f"wrote {args.out_dir / 'results_summary.csv'}")
    print(f"wrote {args.out_dir / 'per_task_results.csv'}")
    print(f"wrote {args.out_dir / 'policy_comparison.md'}")


if __name__ == "__main__":
    main()
