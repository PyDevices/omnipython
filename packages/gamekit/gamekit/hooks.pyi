# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
def parse_defs(source):
    """Return ``{name: [parameter names]}`` for every function defined at the top of a script.

    Args:
        source (str): The script's text.
    """
def params_of(func, table=None):
    """Return the parameter names of a hook function, in order.

    Args:
        func (callable): The function.
        table (dict | None): `parse_defs` of the script it came from.

    Raises:
        TypeError: If no way of reading its parameters works here.
    """
def call_hook(func, values, table=None):
    """Call a hook with the values it names, in whatever order and subset it asks for.

    Args:
        func (callable): The hook.
        values (dict): Everything on offer, such as ``{"pos": ..., "button": ...}``.
        table (dict | None): `parse_defs` of the script it came from.
    """
def takes_no_seconds(func, table=None) -> bool | None:
    """True if ``func`` takes no argument, False if it takes one, None if that isn't known yet.

    The parameters can't be read from a ``.mpy``, a frozen module or a function without a source
    file. The first `call_with_seconds` learns the answer then, and this returns it afterwards.
    """
def call_with_seconds(func, seconds, table=None):
    """Call ``func(seconds)`` if it takes a parameter; return False, having done nothing, if not.

    Args:
        func (callable): The hook, usually ``update``.
        seconds (float): The time since the last frame.
        table (dict | None): `parse_defs` of the script it came from.
    """
def forget() -> None:
    """Drop what was learned about each hook, so a finished game's functions can be collected."""
