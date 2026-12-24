from __future__ import absolute_import, print_function, unicode_literals


def create_instance(c_instance):
    from .main import F1HidMain

    return F1HidMain(c_instance)
