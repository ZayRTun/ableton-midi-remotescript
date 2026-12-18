from __future__ import absolute_import, print_function, unicode_literals


def create_instance(c_instance):
    from .main import F1Main

    return F1Main(c_instance)
