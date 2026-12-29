# Keys and Steps design freeze

The Keys (Notes/Chords) and Steps pages are mature: their interaction
design has been stable across jam sessions and is confirmed rock solid by
the performer. New work on the Session, Mixer/Track and Device layers
shares the controller, the display, the modifier system and the feedback
pipeline with them, so every such change risks silently destabilizing
Keys/Steps behavior.

## Decision

The Keys and Steps interaction design is frozen. The Keys and Steps
sections of `docs/current-features.md` are the settled reference;
`docs/f1hidmain-verification-checklist.md` sections B6–B11 are their
hardware regression surface. Future work must not change Keys/Steps
observable behavior. A Keys/Steps change requires a new ADR that
supersedes this one and re-verifies the affected checklist items.
Work on other layers must keep the Keys/Steps tests green and must not
add shared-mechanism behavior that alters their observable interaction.

## Consequences

- Keys/Steps changes move from "just do it" to "argue in an ADR first".
- The freeze covers interaction design, not internals: refactors that
  keep behavior identical (tests and checklist B6–B11 unchanged) stay
  allowed.
- The performer's jam-session confirmation is the human verification
  evidence for the current design; no new checklist entries are needed
  until a frozen behavior changes.
- Superseded in part by ADR 0006 for held-step knob editing: K1-K4 now set
  held-step values from their absolute knob position. The rest of the freeze
  stands.
