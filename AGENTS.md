## Agent skills

### Issue tracker

Issues live in GitHub Issues for `ZayRTun/ableton-midi-remotescript`, managed with the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Default five-role vocabulary: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` plus `docs/adr/` at the repo root. See `docs/agents/domain.md`.

### Controller Editor template

Before creating, editing, or importing the F1 Controller Editor template, read
[templates/F1Main_Sequencer.nckf1](templates/F1Main_Sequencer.nckf1) and
[docs/controller-editor-template.md](docs/controller-editor-template.md).
Templates must be imported through Controller Editor's Templates pane
(Edit → Open), use proper `.nckf1` single-template format, and keep all pad LEDs
in Indexed mode.
