## Work standard

**Scope**: `F1HidMain` is the active script; all new work lands there. `F1Bridge` is a required runtime dependency of `F1HidMain` (audition notes) — keep it working. The legacy `F1Main` package was removed in the 2026-12-27 cleanup.

**Before any change**: diagnose to root cause. A fix is done when the cause is understood and addressed, not when the symptom disappears. Run the evidence pass: `GLOSSARY.md`, `docs/adr/`, `docs/current-features.md`, `docs/f1hidmain-performance.md`, and the target module's existing patterns. Research the Live API (LOM docs, reference remote scripts, the web) whenever behavior is uncertain.

**Bug fixes are red-green**: write a regression test that reproduces the reported failure first, then the fix that makes it pass.

**Record the work**: root cause and approach rationale go in the GitHub issue (commit message when no issue exists). Write an ADR in `docs/adr/` when a real design decision is made.

**Done** means all of:

- The full unittest suite is green (command in `README.md`).
- The change is covered by new or updated tests.
- Helper (`F1HidMain/helper`) changes pass `cargo test`.
- Behavior verifiable only on real F1 hardware is appended to the verification checklist (`docs/f1hidmain-verification-checklist.md`) and the issue is labeled `ready-for-human`.

## Performance bar

Feedback paths are hot paths: they run at up to 60 Hz on the playhead and on every LOM listener fire.

- Keep updates O(dirty): write only the changed pads, LEDs, and display cells. The helper's dirty-frame scheduler owns timing; the controller sends state.
- Layers stay semantic — `PadColour` / `LedState` from `F1HidMain/feedback.py`; encoding happens once at the surface.
- Respect existing throttles (the 40 ms control-status floor) and add one for any new high-rate feedback.
- Frame-path changes: check the budgets and measurements in `docs/f1hidmain-performance.md`.

**Escape valve**: when a rule here blocks a genuinely better approach, the move is an ADR in `docs/adr/` arguing the case — never a silent workaround. These rules are the floor to beat, not a ceiling.

## Agent skills

### Issue tracker

Issues live in GitHub Issues for `ZayRTun/ableton-midi-remotescript`, managed with the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Default five-role vocabulary: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` plus `docs/adr/` at the repo root. See `docs/agents/domain.md`.
