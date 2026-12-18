from __future__ import absolute_import, print_function, unicode_literals


def create_instance(c_instance):
    from .bridge import F1Bridge

    return F1Bridge(c_instance)
