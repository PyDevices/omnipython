# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# Board code formats with %, as the other board libraries do.
# ruff: noqa: UP031

"""Find out what arguments a game's hook functions take, by name.

MicroPython has no ``inspect.signature``, so the names come from the script's own ``def``
lines. A function that isn't in the script text falls back to its code object on CPython. On
MicroPython, a script with no file behind it (one sent from a computer to the board) has no
text to read, so `call_hook` finds a hook's names by trying the call: see `_call_learning`.
"""

import sys


def _split_params(text):
    """Split a parameter list on its top-level commas."""
    parts = []
    depth = 0
    current = ""
    for ch in text:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += ch
    if current.strip():
        parts.append(current)
    return parts


def parse_defs(source):
    """Return ``{name: [parameter names]}`` for every function defined at the top of a script.

    Args:
        source (str): The script's text.
    """
    found = {}
    lines = source.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith(("def ", "async def ")):
            text = line
            while text.count("(") > text.count(")") and i + 1 < len(lines):
                i += 1
                text += " " + lines[i].strip()
            head = text[text.index("def ") + 4:]
            name = head[:head.index("(")].strip()
            depth = 0
            end = None
            for pos in range(head.index("("), len(head)):
                if head[pos] == "(":
                    depth += 1
                elif head[pos] == ")":
                    depth -= 1
                    if depth == 0:
                        end = pos
                        break
            inner = head[head.index("(") + 1:end]
            names = []
            for part in _split_params(inner):
                part = part.strip()
                if not part or part == "/" or part == "*" or part.startswith("*"):
                    continue
                names.append(part.split("=")[0].split(":")[0].strip())
            found[name] = names
        i += 1
    return found


_learned = {}
_takes_seconds = {}
# `inspect`, looked up on first use: None until then, False once it failed. MicroPython doesn't
# cache a failed import, so trying again on every hook call searched the filesystem each time.
_inspect = None


def forget():
    """Drop what was learned about each hook, so a finished game's functions can be collected."""
    _learned.clear()
    _takes_seconds.clear()


def _cant_read(func):
    return TypeError(
        "can't read the parameters of %r; copy the script to the board and run it from there, "
        "or define the function in a script that has a file" % (func,)
    )


def _known_params(func, table):
    """Return a function's parameter names from the script text or its code, or None if unreadable."""
    name = getattr(func, "__name__", None)
    if table is not None and name in table:
        return table[name]
    code = getattr(func, "__code__", None)
    if code is not None and hasattr(code, "co_varnames") and hasattr(code, "co_argcount"):
        names = list(code.co_varnames[:code.co_argcount])
        return names[1:] if getattr(func, "__self__", None) is not None else names
    global _inspect
    if _inspect is None:
        try:
            import inspect

            _inspect = inspect
        except ImportError:
            _inspect = False
    if not _inspect:
        return None
    try:
        return list(_inspect.signature(func).parameters)
    except (AttributeError, ValueError):
        return None


def params_of(func, table=None):
    """Return the parameter names of a hook function, in order.

    Args:
        func (callable): The function.
        table (dict | None): `parse_defs` of the script it came from.

    Raises:
        TypeError: If no way of reading its parameters works here.
    """
    names = _known_params(func, table)
    if names is None:
        raise _cant_read(func)
    return names


def _binding_failed(exc):
    """True if a TypeError came from matching arguments to parameters, before the body ran.

    A call that fails to bind leaves one frame in the traceback, the caller's. An error inside
    the function's own body leaves at least one more. This reads no message, so it works on
    a build with terse errors. Returns None when the interpreter gives no way to count frames.
    """
    tb = getattr(exc, "__traceback__", None)
    if tb is not None and hasattr(tb, "tb_next"):
        return tb.tb_next is None
    try:
        import io

        out = io.StringIO()
        if hasattr(sys, "print_exception"):
            sys.print_exception(exc, out)
        else:
            import traceback

            traceback.print_exception(exc, exc, tb, file=out)
        frames = out.getvalue().count("File ")
        return frames == 1 if frames else None
    except Exception:  # noqa: BLE001 - any failure here means "can't tell"
        return None


def _try_call(func, args, kwargs):
    """Return ``(True, result)``, or ``(False, None)`` if the arguments didn't fit the function."""
    try:
        return True, func(*args, **kwargs)
    except TypeError as exc:
        if _binding_failed(exc) is True:
            return False, None
        raise


def _subsets(keys):
    """Every subset of ``keys``, the largest first."""
    count = len(keys)
    for size in range(count, -1, -1):
        for mask in range((1 << count) - 1, -1, -1):
            if bin(mask).count("1") == size:  # noqa: FURB161 - MicroPython has no int.bit_count
                yield [keys[i] for i in range(count) if mask & (1 << i)]


def _call_learning(func, values):
    """Call ``func`` with the most of ``values`` it accepts, and remember which names it took.

    Used when nothing can say what the function's parameters are. A function rejects names it
    doesn't have, and missing ones, before its body runs, so each try that doesn't fit costs
    nothing. The first that fits is the real call.
    """
    for names in _subsets(list(values)):
        ok, result = _try_call(func, (), {n: values[n] for n in names})
        if ok:
            _learned[func] = names
            return result
    raise _cant_read(func)


def call_hook(func, values, table=None):
    """Call a hook with the values it names, in whatever order and subset it asks for.

    Args:
        func (callable): The hook.
        values (dict): Everything on offer, such as ``{"pos": ..., "button": ...}``.
        table (dict | None): `parse_defs` of the script it came from.
    """
    names = _known_params(func, table)
    if names is None:
        names = _learned.get(func)
        if names is None:
            return _call_learning(func, values)
    return func(**{n: values[n] for n in names if n in values})


def takes_no_seconds(func, table=None):
    """True if ``func`` takes no argument, False if it takes one, None if that isn't known yet.

    The parameters can't be read from a ``.mpy``, a frozen module or a function without a source
    file. The first `call_with_seconds` learns the answer then, and this returns it afterwards.
    """
    names = _known_params(func, table)
    if names is None:
        takes = _takes_seconds.get(func)
        return None if takes is None else not takes
    return not names


def call_with_seconds(func, seconds, table=None):
    """Call ``func(seconds)`` if it takes a parameter; return False, having done nothing, if not.

    Args:
        func (callable): The hook, usually ``update``.
        seconds (float): The time since the last frame.
        table (dict | None): `parse_defs` of the script it came from.
    """
    names = _known_params(func, table)
    if names is not None:
        if not names:
            return False
        func(seconds)
        return True
    takes = _takes_seconds.get(func)
    if takes is None:
        takes, _ = _try_call(func, (seconds,), {})
        _takes_seconds[func] = takes
        return takes
    if takes:
        func(seconds)
    return takes
