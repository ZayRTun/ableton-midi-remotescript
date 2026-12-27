# Encoder settings menu

Humanization amounts (and future script settings) must be user-adjustable on
a controller where every button and knob is already overloaded and the only
display is four 7-segment characters. We decided to add a flat, one-level
Settings Menu opened by holding BROWSE for 0.5 s (mirroring the existing
TYPE-hold overlay pattern): encoder turn scrolls settings, encoder push enters
edit, turn changes the value, push confirms, BROWSE tap exits. Values persist
to a small JSON file next to the script, loaded at startup. The menu is a
generic list architecture so future settings are new entries, not new
mechanisms; v1 ships exactly three entries: VEL (0–15%, default 8),
STRM (0–25 ms, default 12), TILT (−12…+12, default +6; positive emphasizes
a chord's top note for melodic playing, negative emphasizes the chord's root
pitch for punchy stabs, 0 is off). Setting any amount to its neutral value
is the off state, so no separate toggle exists.

## Consequences

- A new gesture is spent (hold BROWSE); it was chosen because BROWSE's tap
  action (Keys ↔ Steps toggle) naturally extends to "hold to go deeper".
- The Launchpad Pro [MK3] Setup menu (hold Setup, paged grid settings) is the
  closest control-surface precedent for this pattern.
