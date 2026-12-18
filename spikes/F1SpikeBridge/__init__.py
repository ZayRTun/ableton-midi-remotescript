from __future__ import absolute_import, print_function, unicode_literals
from .F1SpikeBridge import F1SpikeBridge


def create_instance(c_instance):
    return F1SpikeBridge(c_instance)
