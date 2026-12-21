# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# Board code formats with %, as the other board libraries do.
# ruff: noqa: UP031

"""Find out what arguments a game's hook functions take, by name.

MicroPython has no ``inspect.signature``, so the names come from the script's own ``def``
lines. A function that isn't in the script text falls back to its code object on CPython.
"""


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


def params_of(func, table=None):
    """Return the parameter names of a hook function, in order.

    Args:
        func (callable): The function.
        table (dict | None): `parse_defs` of the script it came from.

    Raises:
        TypeError: If no way of reading its parameters works here.
    """
    name = getattr(func, "__name__", None)
    if table is not None and name in table:
        return table[name]
    code = getattr(func, "__code__", None)
    if code is not None:
        names = list(code.co_varnames[:code.co_argcount])
        return names[1:] if getattr(func, "__self__", None) is not None else names
    try:
        import inspect

        return list(inspect.signature(func).parameters)
    except (ImportError, AttributeError, ValueError):
        pass
    raise TypeError("can't read the parameters of %r; define it in the script" % (func,))


def call_hook(func, values, table=None):
    """Call a hook with the values it names, in whatever order and subset it asks for.

    Args:
        func (callable): The hook.
        values (dict): Everything on offer, such as ``{"pos": ..., "button": ...}``.
        table (dict | None): `parse_defs` of the script it came from.
    """
    names = params_of(func, table)
    return func(**{n: values[n] for n in names if n in values})
