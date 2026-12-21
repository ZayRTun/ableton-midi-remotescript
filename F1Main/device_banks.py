"""Curated performance banks layered ahead of automatic device banks."""

from dataclasses import dataclass

from .backend import DeviceParameter

PARAMETER_BANK_SIZE = 8


@dataclass(frozen=True)
class BankTemplate:
    name: str
    parameter_names: tuple[str, ...]


@dataclass(frozen=True)
class DeviceBankLayout:
    signature: frozenset[str]
    banks: tuple[BankTemplate, ...]


@dataclass(frozen=True)
class ResolvedBank:
    name: str
    parameters: tuple[DeviceParameter | None, ...]


def normalize_parameter_name(name) -> str:
    return " ".join(str(name or "").strip().casefold().split())


def _names(*names):
    return tuple(normalize_parameter_name(name) for name in names)


DRIFT_LAYOUT = DeviceBankLayout(
    signature=frozenset(
        _names(
            "Osc 1 Wave",
            "Osc 1 Shape",
            "Env 1 Attack",
            "LP Freq",
            "LP Res",
            "Env 2 Attack",
            "Osc 2 Wave",
            "LP Type",
        )
    ),
    banks=(
        BankTemplate(
            "Osc 1 + Amp Env",
            _names(
                "Osc 1 Wave",
                "Osc 1 Oct",
                "Osc 1 Shape",
                "Osc 1 Gain",
                "Env 1 Attack",
                "Env 1 Decay",
                "Env 1 Sustain",
                "Env 1 Release",
            ),
        ),
        BankTemplate(
            "Filter + Filter Env",
            _names(
                "LP Freq",
                "LP Res",
                "HP Freq",
                "LP Mod Amt 1",
                "Env 2 Attack",
                "Env 2 Decay",
                "Env 2 Sustain",
                "Env 2 Release",
            ),
        ),
        BankTemplate(
            "Osc 2 + Character",
            _names(
                "Osc 2 Wave",
                "Osc 2 Oct",
                "Osc 2 Detune",
                "Osc 2 Gain",
                "Noise Gain",
                "LP Type",
                "Key > LPF",
                "LP Mod Src 1",
            ),
        ),
    ),
)

DEVICE_BANK_LAYOUTS = (DRIFT_LAYOUT,)


def _pick_layout(by_name):
    available = set(by_name)
    for layout in DEVICE_BANK_LAYOUTS:
        if layout.signature <= available:
            return layout
    return None


def resolve_device_banks(
    parameters: tuple[DeviceParameter, ...],
) -> tuple[ResolvedBank, ...]:
    """Resolve curated banks first, then compact remaining parameters."""
    parameters = tuple(parameters or ())
    by_name = {}
    for parameter in parameters:
        key = normalize_parameter_name(parameter.name)
        by_name.setdefault(key, []).append(parameter)

    layout = _pick_layout(by_name)
    banks = []
    used_indexes = set()
    if layout is not None:
        for template in layout.banks:
            slots = []
            for normalized_name in template.parameter_names:
                chosen = None
                for candidate in by_name.get(normalized_name, ()):
                    if candidate.index not in used_indexes:
                        chosen = candidate
                        used_indexes.add(candidate.index)
                        break
                slots.append(chosen)
            if any(slot is not None for slot in slots):
                banks.append(ResolvedBank(template.name, tuple(slots)))

    remaining = [
        parameter
        for parameter in parameters
        if parameter.index not in used_indexes
    ]
    default_number = 1
    for offset in range(0, len(remaining), PARAMETER_BANK_SIZE):
        chunk = tuple(remaining[offset:offset + PARAMETER_BANK_SIZE])
        banks.append(ResolvedBank("Default %d" % default_number, chunk))
        default_number += 1
    return tuple(banks)
