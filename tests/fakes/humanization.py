"""Shared deterministic and no-draw RNG stubs for humanization tests."""


class ScriptedRng:
    """Deterministic RNG stub returning a fixed sequence of randint draws."""

    def __init__(self, draws):
        self._draws = list(draws)
        self.calls = 0

    def randint(self, low, high):
        self.calls += 1
        if not self._draws:
            raise AssertionError("unexpected randint draw")
        value = self._draws.pop(0)
        if not low <= value <= high:
            raise AssertionError(
                "draw %r outside randint(%r, %r)" % (value, low, high)
            )
        return value


class NoDrawRng:
    """RNG stub that fails if anything draws while VEL is 0."""

    def __init__(self):
        self.calls = 0

    def randint(self, low, high):
        self.calls += 1
        raise AssertionError("RNG drawn while VEL is 0")

    def random(self):
        self.calls += 1
        raise AssertionError("RNG drawn while VEL is 0")
