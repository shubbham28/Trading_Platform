# Next steps: where this platform is, and what the three reference repos add

Written 2026-11-26. Supersedes the feature claims in `README.md` and
`FEATURE_COMPLETION_REPORT.md`, which predate the rebuild.

## 1. What actually exists here

Verified today, not quoted from docs:

| Piece | State |
|---|---|
| Strategy core | 8 strategies, one implementation shared by backtest and live |
| Backtest engine | Fills at next bar, per-session VWAP, sizing, costs, no look-ahead |
| Persistence | Postgres schema + Alembic migrations, repository layer — applied and verified on a real Postgres 2026-11-26 |
| Risk gate | 11 rules, account > bot > position, records why it refused |
| Bot runner | Polling loop, session clock, reconciliation, halts on drift |
| Order router | Paper auto, live parked in an approval queue |
| Live gating | Per-order ceiling, auto-approve flag with DB check constraint, audit log |
| UI | React: bots, backtests, approvals, kill switch |
| Tests | 545 Python (55s) + 43 Node, no network, no API key, no Postgres |
| Auth | Operator token on the BFF, shared secret on the engine, both fail closed |
| Walk-forward | Out-of-sample harness with parameter-stability reporting |

Never done: **one order against a real Alpaca account.** Six phases of work are
verified against a simulator.

## 2. The three repos — what they are, honestly

None of them is a base for this. One is an index, one is an AGPL C++ desktop
app, one is book notebooks.

**awesome-quant** (30.9k★, curated list, no licence stated)
A directory of ~hundreds of quant libraries with one-line descriptions. Nothing
to import. Its value here is as a lookup when a specific need appears —
indicator libraries (`ta`, `talipp`), exchange calendars, portfolio
optimisation. Entries go stale; check each project's own licence and activity.

**FinceptTerminal** (34.2k★, AGPL-3.0-or-later, C++20 + Qt6 + embedded Python)
A desktop research terminal. The README advertises 100+ data connectors, 16
broker integrations, 37 AI agents, a node editor — self-reported, unverified in
code, and much of the README sells a closed-source Enterprise edition. Ships
monthly because the team's daily work is elsewhere.
**AGPL is the blocker**: copying code, or running a modified build as a service
others reach, obliges you to publish your changes under AGPL. Treat it as a UI
and feature-breadth reference only. A port from C++/Qt to this stack is large.

**machine-learning-for-trading, 3rd ed.** (22.1k★, code MIT, book content ©)
27 chapters of Jupyter notebooks. This is the only one with reusable material.
The relevant chapters are not the ML ones:
- Ch 16 — backtest overfitting: Deflated Sharpe Ratio, White's Reality Check
- Ch 18 — transaction costs and execution modelling
- Ch 19 — risk management and kill switches
- Ch 25 — live trading systems; names Alpaca explicitly
- Ch 26 — MLOps: drift detection, safe rollout, circuit breakers
Note the 3rd edition may still be pre-launch, and `daily_bars.parquet` is
AlgoSeek-copyrighted — do not vendor it.

## 3. The gap each one actually fills

| You have | They have that you don't |
|---|---|
| Execution, risk, audit, live gating | — (ML4T ch 25 is a design reference, not better code) |
| A correct backtest engine | ML4T ch 16: whether a backtest *result* is real (DSR, reality check) |
| 8 hand-written strategies | ML4T ch 6–15: feature engineering and alpha research method |
| A functional React UI | Fincept: breadth of what a terminal shows |
| Alpaca only | awesome-quant: the shortlist when you outgrow one data vendor |

The honest read: **your execution layer is ahead of all three.** What you're
missing is upstream — no evidence that any of the 8 strategies has an edge — and
downstream — nothing has touched a real broker.

## 4. Plan

### Phase A — make it real (blocking, do first)
1. ~~Apply migrations to a real Postgres.~~ **Done 2026-11-26** — clean upgrade,
   no model/schema drift, downgrade round-trip survives an `awaiting_approval`
   row, JSONB and `numeric` round-trip through the repository layer. Details in
   `TODOS.md`. The test suite still runs on SQLite, so concurrency and lock
   behaviour remain untested.
2. Confirm which Alpaca data plan the keys are on. IEX-only is ~2% of
   consolidated volume — every VWAP and opening-range number is untrustworthy
   until this is answered. Blocks Phase B.
3. One full paper session against actual Alpaca. Reconcile fills, positions and
   equity against their dashboard at the close. Fix what differs.
4. ~~Add auth to the Node BFF.~~ **Done 2026-11-26.** Two layers, because
   the engine's port was published and the engine is what approves live orders:
   the BFF checks the operator's `AUTH_TOKEN` on every `/api` route, and the
   engine checks a shared `ENGINE_SHARED_SECRET` on every route but `/health`
   and the docs. Both fail closed — an unset value refuses rather than allows.
   The engine's port 8000 is no longer published to the host. The UI has a
   token gate and drops the token on any 401. Verified against the running
   stack, not a simulator: see `TODOS.md`.
5. **Partly done 2026-11-26.** The runner is now a supervised compose service
   (`--profile runner`, `restart: unless-stopped`), so a crash brings it back
   instead of leaving it gone. Picking a host is still open (D4).

### Phase B — find out if anything has an edge (borrow from ML4T ch 16)
6. ~~Walk-forward harness: train/validate splits, out-of-sample only.~~
   **Done 2026-11-26** — `python_backend/app/walkforward.py`, 28 tests. Picks
   parameters on each training window, scores only on the window after it, and
   stitches the test windows into one out-of-sample curve. Records
   `n_candidates` so step 7 can deflate the surviving Sharpe without re-running
   anything. Not yet run on real data: that needs step 2.
7. Deflated Sharpe Ratio + White's Reality Check over the 8 strategies. Expect
   most to fail. That is the point — this is the filter that decides what is
   allowed near money.
8. Exchange calendar via `exchange_calendars` (TODOS, Phase 1). Half-days
   currently leave positions open overnight.
9. Realistic cost model — spread and slippage, not a flat commission
   (ML4T ch 18).

### Phase C — only once something survives B
10. Multi-symbol support in the engine. Needed for real sector rotation and for
    portfolio-level risk.
11. Per-day live order cap (today's ceiling is per order; nothing caps count).
12. Time-boxed auto-approve — the flag covers a period when nobody is watching,
    so it should expire on its own.

### Not doing
- Porting anything from FinceptTerminal. AGPL + C++.
- ML models on price data before Phase B says the simple strategies work.
- A second data vendor before Phase A.2 answers whether one is needed.
