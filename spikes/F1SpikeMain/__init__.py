from __future__ import absolute_import, print_function, unicode_literals
from .F1SpikeMain import F1SpikeMain


def create_instance(c_instance):
    return F1SpikeMain(c_instance)
