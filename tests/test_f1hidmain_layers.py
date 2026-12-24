"""Declarative layer table validation tests for F1HidMain."""

import unittest

from F1HidMain import (
    device_layer,
    mixer_layer,
    sequencer_layer,
    session_layer,
)
from F1HidMain.layers import (
    ACTION_DETAIL_VIEW_TOGGLE,
    ACTION_LAYER_MENU,
    ACTION_RECORD_QUANTIZATION_CYCLE,
    ACTION_RECORD_TOGGLE,
    ACTION_TRANSPORT_TOGGLE,
    ACTION_UNDO,
    LAYERS,
    PHYSICAL_CONTROLS,
    RESERVED,
    LayerDeclaration,
    declarations_from_modules,
    layer_problems,
    validate_layers,
)

LAYER_MODULES = (
    session_layer,
    mixer_layer,
    device_layer,
    sequencer_layer,
)
BUILTIN_DECLARATIONS = declarations_from_modules(LAYER_MODULES)


def declaration_with_overrides(base, **overrides):
    bindings = dict(base.bindings)
    bindings.update(overrides)
    removed = [
        control for control, action in overrides.items() if action is None
    ]
    for control in removed:
        del bindings[control]
    return LayerDeclaration(
        name=base.name,
        bindings=bindings,
        modifier_buttons=base.modifier_buttons,
    )


class BuiltinLayerTableTests(unittest.TestCase):
    def test_builtin_tables_validate(self):
        self.assertEqual(layer_problems(BUILTIN_DECLARATIONS), [])
        validate_layers(BUILTIN_DECLARATIONS)

    def test_layers_cover_every_physical_control(self):
        for declaration in BUILTIN_DECLARATIONS:
            for control in PHYSICAL_CONTROLS:
                self.assertIn(
                    control,
                    declaration.bindings,
                    "%s misses %s" % (declaration.name, control),
                )

    def test_layer_names_follow_menu_order(self):
        self.assertEqual(
            tuple(declaration.name for declaration in BUILTIN_DECLARATIONS),
            LAYERS,
        )

    def test_shared_jobs_stay_on_the_same_buttons_in_every_layer(self):
        for control, action in (
            ("SYNC", ACTION_TRANSPORT_TOGGLE),
            ("QUANT", ACTION_RECORD_QUANTIZATION_CYCLE),
            ("CAPTURE", ACTION_RECORD_TOGGLE),
            ("REVERSE", ACTION_UNDO),
            ("TYPE", ACTION_DETAIL_VIEW_TOGGLE),
            ("SHIFT", ACTION_LAYER_MENU),
        ):
            for declaration in BUILTIN_DECLARATIONS:
                if declaration.name == "SEQUENCER" and control == "TYPE":
                    continue  # Sequencer TYPE is reserved (Keys/Steps job)
                self.assertEqual(
                    declaration.binding(control), action,
                    "%s %s" % (declaration.name, control),
                )
            self.assertEqual(
                session_layer.DECLARATION.binding(control), action
            )
            self.assertEqual(
                mixer_layer.DECLARATION.binding(control), action
            )
            self.assertEqual(
                device_layer.DECLARATION.binding(control), action
            )

    def test_session_clip_grid_pads_have_unique_action_ids(self):
        declaration = session_layer.DECLARATION
        actions = [
            declaration.binding("PAD%d" % index) for index in range(16)
        ]
        self.assertEqual(len(set(actions)), 16)
        for action in actions:
            self.assertTrue(action.startswith("session.clip.tap."))

    def test_session_declares_ticket23_controls(self):
        # Ticket 23 replaced the ticket-22 RESERVED placeholders with the
        # real Session bindings (BROWSE tap stays reserved: its role is the
        # scene-launch/scene-scroll modifier).
        declaration = session_layer.DECLARATION
        self.assertEqual(
            declaration.binding("SIZE"), "session.send_slot.cycle"
        )
        self.assertEqual(declaration.binding("BROWSE"), RESERVED)
        self.assertEqual(
            declaration.binding("ENCODER_TURN"), "session.window.scroll"
        )
        for lane, button in enumerate(("S1", "S2", "S3", "S4")):
            self.assertEqual(
                declaration.binding(button), "lane.stop.%d" % (lane + 1)
            )
        for index in range(4):
            self.assertEqual(
                declaration.binding("K%d" % (index + 1)),
                "session.send.level.%d" % (index + 1),
            )
            self.assertEqual(
                declaration.binding("F%d" % (index + 1)),
                "session.volume.fader.%d" % (index + 1),
            )

    def test_session_modifier_buttons(self):
        self.assertEqual(
            session_layer.DECLARATION.modifier_buttons,
            frozenset({"BROWSE", "CAPTURE", "REVERSE"}),
        )

    def test_mixer_and_device_keep_browse_as_modifier(self):
        self.assertEqual(
            mixer_layer.DECLARATION.modifier_buttons, frozenset({"BROWSE"})
        )
        self.assertEqual(
            device_layer.DECLARATION.modifier_buttons, frozenset({"BROWSE"})
        )
        # Ticket 27: Sequencer adds TYPE (Keys tap/hold), S1/S3/S4 (Keys
        # modifiers and Steps combos) and SIZE (Steps batch toggle).
        self.assertEqual(
            sequencer_layer.DECLARATION.modifier_buttons,
            frozenset({"TYPE", "SIZE", "S1", "S3", "S4"}),
        )


class LayerValidationRuleTests(unittest.TestCase):
    def make_layer(self, bindings=None, name="TEST", modifier_buttons=()):
        return LayerDeclaration(
            name=name,
            bindings=(
                bindings
                if bindings is not None
                else dict(session_layer.DECLARATION.bindings)
            ),
            modifier_buttons=modifier_buttons,
        )

    def test_missing_binding_is_reported(self):
        layer = self.make_layer()
        del layer.bindings["PAD7"]
        problems = layer_problems((layer,))
        self.assertTrue(
            any("PAD7 has no binding" in problem for problem in problems)
        )

    def test_unknown_control_is_reported(self):
        layer = self.make_layer()
        layer.bindings["PAD16"] = "test.pad"
        problems = layer_problems((layer,))
        self.assertTrue(
            any("unknown control PAD16" in problem for problem in problems)
        )

    def test_invalid_action_id_is_reported(self):
        layer = self.make_layer()
        layer.bindings["SIZE"] = "Not an action"
        problems = layer_problems((layer,))
        self.assertTrue(
            any("invalid action" in problem for problem in problems)
        )

    def test_duplicate_action_within_a_layer_is_reported(self):
        layer = self.make_layer()
        layer.bindings["SIZE"] = layer.bindings["PAD0"]
        problems = layer_problems((layer,))
        self.assertTrue(
            any(
                "session.clip.tap.0 is bound to" in problem
                for problem in problems
            )
        )

    def test_same_action_on_different_buttons_across_layers(self):
        first = self.make_layer(name="FIRST")
        second = self.make_layer(name="SECOND")
        # SECOND moves the clip-grid action onto SIZE while FIRST keeps
        # it on PAD0: the same action must not change physical buttons.
        second.bindings["SIZE"] = first.bindings["PAD0"]
        second.bindings["PAD0"] = RESERVED
        problems = layer_problems((first, second))
        self.assertTrue(
            any(
                "session.clip.tap.0 is bound to PAD0 in layer FIRST"
                in problem
                for problem in problems
            )
        )

    def test_same_action_on_the_same_button_across_layers_is_valid(self):
        first = self.make_layer(name="FIRST")
        second = self.make_layer(name="SECOND")
        problems = layer_problems((first, second))
        self.assertEqual(problems, [])

    def test_modifier_must_be_a_declared_button(self):
        layer = self.make_layer(modifier_buttons=("S1", "PAD0", "SHIFT"))
        problems = layer_problems((layer,))
        self.assertTrue(
            any("SHIFT cannot be a modifier" in problem
                for problem in problems)
        )
        self.assertTrue(
            any("PAD0 is not a button" in problem for problem in problems)
        )
        layer.bindings.pop("S1")
        problems = layer_problems((layer,))
        self.assertTrue(
            any("modifier S1 has no binding" in problem
                for problem in problems)
        )

    def test_shift_must_open_the_layer_menu(self):
        layer = self.make_layer()
        layer.bindings["SHIFT"] = "test.other"
        problems = layer_problems((layer,))
        self.assertTrue(
            any("SHIFT must be bound" in problem for problem in problems)
        )

    def test_duplicate_layer_names_are_reported(self):
        first = self.make_layer(name="SAME")
        second = self.make_layer(name="SAME")
        problems = layer_problems((first, second))
        self.assertTrue(
            any("duplicate layer name" in problem for problem in problems)
        )

    def test_validate_layers_raises_with_all_problems(self):
        layer = self.make_layer()
        del layer.bindings["PAD7"]
        layer.bindings["SHIFT"] = "test.other"
        with self.assertRaises(ValueError) as raised:
            validate_layers((layer,))
        message = str(raised.exception)
        self.assertIn("PAD7 has no binding", message)
        self.assertIn("SHIFT must be bound", message)


class LayerHandlerDefaultTests(unittest.TestCase):
    def test_reserved_default_handler_rejects_events_and_paints_off(self):
        from F1HidMain.layers import LayerContext, LayerHandler
        from tests.fakes.f1hid import FakeSurfaceOutput
        from tests.fakes.live import FakeSong

        from F1HidMain.backend import LomLiveBackend

        surface = FakeSurfaceOutput()
        context = LayerContext(
            LomLiveBackend(FakeSong()), surface, None, lambda: 0.0
        )
        handler = LayerHandler(context)
        self.assertFalse(handler.handle_pad_press(0, None))
        self.assertFalse(handler.handle_pad_press(0, "BROWSE"))
        self.assertFalse(handler.handle_button_action("test.x", "S1", None))
        self.assertFalse(handler.handle_encoder(1, None))
        self.assertFalse(handler.handle_knob(0, 100, None))
        self.assertFalse(handler.handle_fader(3, 100, None))
        self.assertIsNone(handler.display_idle_value())
        handler.render_pads(surface)
        handler.render_bottom_leds(surface)
        for index in range(16):
            self.assertIs(surface.pad_colours[index].name, "OFF")
        from F1HidMain.feedback import LedState

        self.assertEqual(
            surface.bottom_leds,
            {index: (LedState.OFF, LedState.OFF) for index in (1, 2, 3, 4)},
        )


if __name__ == "__main__":
    unittest.main()
