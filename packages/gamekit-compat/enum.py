# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# Board code formats with %, as the other board libraries do.
# ruff: noqa: UP031
"""Give a board the `enum.Enum` and `enum.IntEnum` that Code the Classics uses."""


class _EnumType(type):
    def __new__(mcs, name, bases, ns):
        members = []
        for key in list(ns):
            if key.startswith("_") or callable(ns[key]) or isinstance(ns[key], (classmethod, staticmethod, property)):
                continue
            members.append(key)
        cls = type.__new__(mcs, name, bases, dict(ns))
        cls._members_ = []
        cls._by_value_ = {}
        for key in members:
            member = cls._make(key, ns[key])
            type.__setattr__(cls, key, member)
            cls._members_.append(member)
            cls._by_value_.setdefault(member._value_, member)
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
    """A fixed set of named values; `Color.RED.name` and `.value` work."""

    @classmethod
    def _make(cls, key, value):
        member = object.__new__(cls)
        member._name_ = key
        member._value_ = value
        return member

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


try:
    Enum = _EnumType("Enum", (Enum,), {})
except (AttributeError, TypeError):
    # MicroPython has no metaclasses: a subclass keeps its plain class
    # attributes, so State.MENU stays the value it was given, which compares
    # and hashes as a token does.
    pass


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
