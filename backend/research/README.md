# Research test tools, review protocol v2

Run commands from `IAD591_AIOT/backend` using `.\.venv\Scripts\python.exe` in PowerShell. Raw images/logs/results belong outside Git, under `../../output/Group1_SmartParking_ResearchTests/`. The two acquired dev scenes remain unchanged. These commands do not operate the physical camera unless `research.lab capture` is explicitly used.

## Product tracker and independent billing oracle

```powershell
.\.venv\Scripts\python.exe -m research.tracker_experiment_v2 --output '..\..\output\Group1_SmartParking_ResearchTests\Test2_v2_NewRun' --suite all --visits 100 --seeds 591
```

The matrix has five policies: S0 immediate/confirmation-time; S1 immediate/last-seen-time; S2 K=1/last-seen; S3 K=2/last-seen; S4 K=3/last-seen. K is tolerated misses, so K=2 closes on miss 3. Explicit `exit_estimator` is a research argument on the real product tracker. The existing production defaults are preserved.

The `all` suite runs the independent tariff gate, p=0 once per policy/seed, positive-rate Markov matrices, scripted F0–F6/monthly cases, and second-level tariff/arrival-phase boundaries. The random matrix is 8,500 visit executions per seed; scripted/boundary cases add executions. Policy replays are paired, not new physical visits. Use `--seeds 591 592 593` for three predeclared seeds. `--phase confirmation` labels a run only after the protocol is fixed; it does not turn simulation into real-camera evidence.

Useful subsets:

```powershell
.\.venv\Scripts\python.exe -m research.tracker_experiment_v2 --output '..\.tmp\v2_zero' --suite zero --visits 100
.\.venv\Scripts\python.exe -m research.tracker_experiment_v2 --output '..\.tmp\v2_scripted' --suite scripted
.\.venv\Scripts\python.exe -m research.tracker_experiment_v2 --output '..\.tmp\v2_boundaries' --suite boundaries
```

Every execution uses private in-memory SQLite and the real `process_scan`; it never connects to the deployment DB, calls a VLM or delivers Telegram messages. `billing_oracle.py` imports no product billing/config code. Ground truth is computed before injection: ideal fault-free first/last sightings, plus physical arrival/departure. Reference times are never shifted to forgive missed readings. Reports include both fee accuracies/MAEs, signed timestamp errors, confirmation delay, extra sessions, identity errors, false entry/exit messages, realized error rate and burst length. Partial rows survive gate failures.

Outputs: `manifest.json`, source copies and hashes, `tariff_checks.json`, `visits.csv`, `summary.json` and compressed `trace-*.jsonl.gz`. Each trace includes truth, observations, skipped API/camera frames, generated events and persistent missing-read counters. Never combine the previous v1 6,400-run results with v2 as if they shared a reference definition.

## Historical prompt provenance

```powershell
.\.venv\Scripts\python.exe -m research.prompt_archive --audit
.\.venv\Scripts\python.exe -m research.prompt_archive --commit 42f6202 --output '..\.tmp\historical_prompt.json'
```

Git has three versions of `backend/app/prompts.py`; all use car lists. The earliest available prompt is bundled in `research/prompts/oldest_archived.json`, with the full commit and original source SHA-256. It predates the current obstacle/paper-card rules. **The still-earlier ordered-four-slot prompt described in the paper was not found**, including the checked dangling objects. The archive is not a reconstruction of that missing prompt. Report this limitation when comparing A/B. The study also changes the historical output schema; do not call A/B a pure positional-instruction ablation.

`prompt_archive` reads only literal AST values; it never executes historical source. A custom JSON bundle can provide the missing original later, or an explicitly declared reconstruction. Required keys: `format` (`cars` or `slots`), `prompt` (`system`, `user`, `schema`), `provenance` (`authenticity`: `archived_git`, `provided_unverified` or `reconstructed`). Archived bundles are checked back against Git; changing a prompt while retaining its Git provenance is rejected.

## A/B/C study and dry run

```powershell
.\.venv\Scripts\python.exe -m research.ablation --dataset '..\..\output\Group1_SmartParking_ResearchTests\dataset' --output '..\..\output\Group1_SmartParking_ResearchTests\Test1B_Dev' --split dev --old-prompt research/prompts/oldest_archived.json
```

Default is dry run: no client is initialized and no paid request is made. A uses the supplied historical prompt and a minimal output adapter. B uses the current prompt and the minimal adapter. C runs the product `normalize_slots` on **the exact same B raw response**. The adapter never uses coordinates to repair a slot, never selects a collision by confidence and never deduplicates identity; unresolved/missing/conflicting entries are errors, not inferred empty bays. Only representation/plate formatting is normalized. C records rules at their actual product branches (fallback, logged-only disagreement, collision move/drop, duplicate removal, calibrated assignment/drop).

For an approved paid run, append `--execute --max-calls N --max-usd X`; select a fixed `--model` snapshot if changing the default. The USD circuit breaker runs after a response; it is not a provider-side hard spending cap. Unknown billable usage stops further calls. Resume in the same output directory with identical protocol. C makes zero extra provider calls. Pipeline cost is attributed to both B and C for comparing alternatives, but the study spending ledger counts their shared API call only once.

Reuse B responses from the model-ranking run:

```powershell
.\.venv\Scripts\python.exe -m research.ablation --dataset '..\..\output\Group1_SmartParking_ResearchTests\dataset' --output '..\..\output\Group1_SmartParking_ResearchTests\Test1B_Dev' --old-prompt research/prompts/oldest_archived.json --reuse-new-run '..\..\output\Group1_SmartParking_ResearchTests\Test1_Dev' --reuse-only
```

`--reuse-only` never calls a provider; results remain incomplete if A is missing. Resume with `--execute` and the approved limits to acquire A. Reuse is refused when the image/model-input/annotation/prompt hashes, model snapshot, source pipeline, split or API parameters differ. `--replay-calls PATH` re-evaluates saved A/B JSONL offline with the same validation. Offline synthetic fixture outputs are software checks, not OV3660 accuracy measurements.

Outputs: raw A/B `calls.jsonl`, derived `branches.jsonl`, `branch_metrics.csv`, `transitions.csv`, `metrics.json`. Slot and scene transitions report corrected/introduced/remaining-wrong/unchanged-correct; non-evaluable API failures are separate. Repeat 0 is the primary independent-image analysis and McNemar/Holm family; all three repeats contribute to stability/latency/cost summaries. Rule evidence, response IDs and hashes let a reviewer verify that B/C were not separate model draws. API+processor latency excludes the camera/upload path and is named accordingly.

## Held-out order and study lock

1. Finish dev and choose the old prompt/model/settings before seeing held-out results.
2. Complete the planned 120 original images and human labels, then `python -m research.lab freeze`.
3. Run the ablation command with `--split test --seal` (same dataset/model/old-prompt choices) **before any model-ranking or ablation held-out calls**. This writes `ablation_frozen.json` without calling a provider.
4. Execute model ranking with the approved budget; execute the sealed ablation in its own output directory and optionally reuse the ranking responses. Each study has its own logical-run lock; resumes require identical manifests. A second output directory cannot be used to select a better held-out result.

Only two dev scenes have been acquired at preparation time; freeze/seal correctly reject an incomplete held-out set. Follow `docs/research-test-plan.md` for the 24 physical trials and the independent ground-truth/video protocol.
