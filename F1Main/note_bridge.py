"""Interface between the controller and the F1Bridge note bridge."""

from typing import Protocol


class NoteBridge(Protocol):
    def send_note_on(self, note: int, velocity: int = 100, channel: int = 0) -> None: ...

    def send_note_off(self, note: int, channel: int = 0) -> None: ...

    def send_note(
        self,
        note: int,
        velocity: int = 100,
        channel: int = 0,
        duration: float = 0.25,
    ) -> None: ...
