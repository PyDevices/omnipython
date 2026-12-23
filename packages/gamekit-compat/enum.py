# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# Board code formats with %, as the other board libraries do.
# ruff: noqa: UP031
"""Give a board the `enum.Enum` and `enum.IntEnum` that Code the Classics uses."""


def _plain_names(ns):
    """Return the names in a class body that are members: not underscored, not methods."""
    names = []
    for key in list(ns):
        value = ns[key]
        if key.startswith("_") or callable(value) or isinstance(value, (classmethod, staticmethod, property)):
            continue
        names.append(key)
    return names


def _fill(cls, ns):
    """Replace each plain value in ``ns`` with a member of ``cls``, and record the members on it."""
    members = []
    by_value = {}
    for key in _plain_names(ns):
        member = object.__new__(cls)
        member._name_ = key
        member._value_ = ns[key]
        setattr(cls, key, member)
        members.append(member)
        by_value.setdefault(member._value_, member)
    cls._members_ = members
    cls._by_value_ = by_value
    cls.__members__ = {member._name_: member for member in members}


class _EnumType(type):
    """Builds members when a class is made: this is what lets ``list(State)`` and ``State["MENU"]`` work."""

    def __new__(mcs, name, bases, ns):
        cls = type.__new__(mcs, name, bases, dict(ns))
        _fill(cls, ns)
        return cls

    def __iter__(cls):
        return iter(cls._members_)

    def __len__(cls):
        return len(cls._members_)

    def __contains__(cls, item):
        for member in cls._members_:
            if member is item:
                return True
        return False

    def __call__(cls, value):
        for member in cls._members_:
            if member is value:
                return value
        try:
            return cls._by_value_[value]
        except (KeyError, TypeError):
            raise ValueError("%r is not a valid %s" % (value, cls.__name__))

    def __getitem__(cls, name):
        for member in cls._members_:
            if member._name_ == name:
                return member
        raise KeyError(name)


class Enum:
    """A fixed set of named values; `Color.RED.name` and `.value` work.

    On a port with no metaclasses (MicroPython, CircuitPython) a subclass needs `finish` above it
    to turn its values into members; the README lists what else differs there.
    """

    def __new__(cls, value):
        # Only reached where there are no metaclasses: a metaclass answers ``State(1)`` itself.
        members = getattr(cls, "_members_", None)
        if members is None:
            raise TypeError("put @enum.finish above class %s: this port has no metaclasses" % cls.__name__)
        if isinstance(value, cls):
            return value
        try:
            return cls._by_value_[value]
        except (KeyError, TypeError):
            raise ValueError("%r is not a valid %s" % (value, cls.__name__))

    @property
    def name(self):
        return self._name_

    @property
    def value(self):
        return self._value_

    def __repr__(self):
        return "<%s.%s: %r>" % (type(self).__name__, self._name_, self._value_)

    def __str__(self):
        return "%s.%s" % (type(self).__name__, self._name_)

    def __hash__(self):
        return hash(self._name_)


class _EnumClass:
    """Stands in for a finished enum class where there are no metaclasses, so ``for d in State`` works.

    A class can't be iterable there, so the name is bound to this wrapper instead: it iterates, has
    a length, answers ``State(1)`` and ``State["MENU"]``, and hands any other name to the class.
    """

    def __init__(self, cls):
        self._cls = cls

    def __getattr__(self, name):
        return getattr(self._cls, name)

    def __iter__(self):
        return iter(self._cls._members_)

    def __len__(self):
        return len(self._cls._members_)

    def __contains__(self, item):
        for member in self._cls._members_:
            if member is item:
                return True
        return False

    def __call__(self, value):
        return self._cls(value)

    def __getitem__(self, name):
        for member in self._cls._members_:
            if member._name_ == name:
                return member
        raise KeyError(name)

    def __repr__(self):
        return repr(self._cls)


def _has_metaclasses():
    """Say whether this port can subclass a class made by a metaclass."""
    try:
        class _Meta(type):
            pass

        base = _Meta("_Base", (), {})

        class _Sub(base):
            pass
    except TypeError:
        return False
    return True


if _has_metaclasses():
    Enum = _EnumType("Enum", (Enum,), {})

    def finish(cls):
        """Do nothing: here a class's members are made as it is written."""
        return cls

else:

    def finish(cls):
        """Turn the values in a class body into members, for a port with no metaclasses.

        Put it above each ``Enum`` or ``IntEnum`` subclass: ``State.MENU.name``, ``State.MENU.value``,
        ``State(1)`` and ``State.__members__`` then work. ``list(State)``, ``len(State)``,
        ``member in State`` and ``State["MENU"]`` need a metaclass, so they don't: `gamekit.run`
        gets them by finishing each enum class through `_iterable` as it loads a game.
        """
        _fill(cls, {key: cls.__dict__[key] for key in _plain_names(cls.__dict__)})
        return cls

    def _iterable(names):
        """Return a decorator that finishes a class and wraps it so it iterates, members in ``names`` order.

        A class body's names come back in no set order here, so the caller reads them from the source.
        """

        def decorate(cls):
            finish(cls)
            members = cls._members_
            members.sort(key=lambda member: names.index(member._name_) if member._name_ in names else len(names))
            return _EnumClass(cls)

        return decorate


class IntEnum(Enum):
    """An `Enum` whose members also compare and add as integers."""

    def __int__(self):
        return self._value_

    def __index__(self):
        return self._value_

    def __eq__(self, other):
        if isinstance(other, Enum):
            return self is other
        return self._value_ == other

    def __ne__(self, other):
        return not self.__eq__(other)

    def __lt__(self, other):
        return self._value_ < int(other)

    def __le__(self, other):
        return self._value_ <= int(other)

    def __gt__(self, other):
        return self._value_ > int(other)

    def __ge__(self, other):
        return self._value_ >= int(other)

    def __hash__(self):
        return hash(self._value_)

    def __add__(self, other):
        return self._value_ + int(other)

    def __radd__(self, other):
        return int(other) + self._value_

    def __sub__(self, other):
        return self._value_ - int(other)

    def __rsub__(self, other):
        return int(other) - self._value_
