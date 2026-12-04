# Context Budget Breakdown

- Trajectory: `task1_short_term\logs\p3_budget_demo\explore_compaction_scratchpad_none_react_20261204_201828_run1\explore_legacy_untested\llm.jsonl`
- Run id: `explore_compaction_scratchpad_none_react_20261204_201828_run1/explore_legacy_untested`
- Beginning: `call` `step1`
- End: `call` `step16`
- Agent requests: 16
- Peak agent request: 6,735 tokens
- Compaction summary calls: 1

| Component | Beginning tokens | Beginning share | End tokens | End share | Change |
|---|---:|---:|---:|---:|---:|
| System prompt | 133 | 12.4% | 133 | 3.6% | +0 |
| Tool schemas | 867 | 80.8% | 867 | 23.3% | +0 |
| Scratchpad/Notes | 0 | 0.0% | 59 | 1.6% | +59 |
| Tool Observations | 0 | 0.0% | 2,452 | 66.0% | +2,452 |
| Conversation History | 73 | 6.8% | 204 | 5.5% | +131 |
| **Total** | **1,073** | **100.0%** | **3,715** | **100.0%** | **+2,642** |

## How the Budget Changes

Across **16** agent requests the context changed from **1,073** to **3,715** tokens (+2,642); the peak was **6,735** tokens. The largest increase is **Tool Observations** (+2,452 tokens). Tool schemas stay constant at **867** tokens, so the budget change comes from messages. The log contains **1** compaction summary call(s), so part of the trajectory replaced older transcript with a compact scratchpad. The final request is **3,020** tokens below the peak, which is the visible effect of compaction. The scratchpad grows to **59** tokens at the end, showing where compaction moved durable task state. Tool observations accumulate as the agent reads files and runs commands; this is usually the dominant growth term in a long trajectory.
