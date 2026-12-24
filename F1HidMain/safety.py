"""Defensive numeric and backend-call helpers shared by F1HidMain modules."""

import math


def finite_float(value, default):
    """Return ``value`` as a float when finite, otherwise ``default``."""
    try:
        number = float(value)
    except Exception:
        return default
    if not math.isfinite(number):
        return default
    return number


def safe_call(call, *args, default=None):
    """Call a backend/LOM operation, returning ``default`` on any failure."""
    try:
        return call(*args)
    except Exception:
        return default


def safe_bool(call, *args, default=False):
    return bool(safe_call(call, *args, default=default))


def safe_float(call, *args, default=0.0):
    return finite_float(safe_call(call, *args, default=default), default)
