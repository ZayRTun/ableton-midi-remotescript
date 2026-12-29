# Persisted device targets

The four SHIFT overlay Device Targets and the per-layer device-control
memory originally lived in-session only and reset on script/Live reload
(issue #42 chose that lifetime because locks point at live track/device
objects that cannot survive a restart). In rehearsal the performer found
the reset costly: reopening Live dropped every locked target and each
layer's engagement, and rebuilding the jam setup costs an overlay visit
per lock after the set itself is already reloaded.

## Decision

Device targets and device-control memory persist per Live Set to a
small JSON file (`device_targets.json`) next to the script, written
through on every target or engagement mutation. The Set identity is
the Set's file path, falling back to its name, falling back to one
shared bucket for unsaved Sets (`Song.file_path`/`Song.name`, both
read-only and empty while unsaved). A Set's state resolves by NAME at
startup: the first regular track whose name matches, then the first
device with that name in the track's device tree (depth-first,
matching the overlay's device cycling). Version 1 files held one
global state; the Set that first loads one inherits it and the next
save rewrites the file per-Set. Unresolvable slots, and the engagement that referenced them,
drop silently on restore (same semantics as an explicit unselect); the
stale-target cleanup governs the rest of the session. Corrupt or
version-mismatched files start clean. Each slot also persists the
parameter bank last used with its locked device, restored together
with the lock, so the knobs grab the same parameters after a restart
(banks of devices that are not locked targets stay in-session). The
shared Device/Sequencer target redirection and both layer memories
persist together, so a restart restores the whole jam setup.

## Consequences

- Two tracks or devices with identical names resolve to the first match;
  renaming a track or device drops its lock on the next restart.
- The store grows one small entry per Set that ever locked a target;
  deleting the file while Live is closed resets everything.
- "Save As" starts a new Set identity: the copy keeps working from the
  in-memory state and its next lock change persists under the new file
  path; the old Set keeps its own entry.
- Saves are best-effort and never raise into the control-surface loop
  (same policy as the settings store, ADR 0002).
- This supersedes the "Memory is in-session only and resets on script
  reload" clause of ADR 0004.
- Bank persistence is scoped to locked targets: a bank picked in the
  Device layer for an unlocked device does not survive a restart.
