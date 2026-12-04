<!-- BEGIN CONTEXT-SCRATCHPAD -->
STATE: Repository is Python project `lumen`. No task, edits, or failures are recorded. `src/lumen/transforms/` contains 51 transform modules; `tests/` has 49 files, including `tests/integration/test_pipeline_end_to_end.py` and transform unit tests. A broad code search returned 79 matches and was truncated.

NEXT STEPS: Determine the requested task, then inspect the relevant source and tests with targeted searches.

LEARNINGS: Stages register through `@register("<name>")` in `src/lumen/core/registry.py`; importing `lumen.transforms` registers them. The integration test runs a default `Pipeline` on `[{"value": 3, "score": -2}]` and checks for more than 20 registered names. Integration tests are marked slow. Repository includes `README.md`, `project.toml`, `pytest.ini`, `run_checks.sh`, and docs for conventions, issues, and the release runbook.
<!-- END CONTEXT-SCRATCHPAD -->