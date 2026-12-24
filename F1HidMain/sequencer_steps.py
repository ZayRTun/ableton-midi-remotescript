"""Sequencer Steps view shell (ticket 27; ticket 29 delivers the editor).

Ticket 27 establishes the Sequencer Keys/Steps sub-mode switch: entering
Steps shows ``St`` on the display and leaves every pad, button and S bottom
LED at the reserved-default state (off, no action). The shared
``SequencerEngine`` keeps the Keys/Steps Context device controls
(K1-K4/F1-F4) live. Steps page/loop/auto-follow/step-editing feedback lands
with tickets 29-32.
"""

from .layers import LayerHandler
from .sequencer_state import SequencerEngine

STEPS_DISPLAY = "St"


class StepsSubMode(LayerHandler):
    """Reserved-default Steps shell; ticket 29 overrides the editor hooks."""

    __module__ = __name__

    def __init__(self, context, engine=None):
        super(StepsSubMode, self).__init__(context)
        self._model = (
            engine if engine is not None else SequencerEngine(context)
        )

    @property
    def model(self):
        return self._model

    def display_idle_value(self):
        return STEPS_DISPLAY
