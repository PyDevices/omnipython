# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Tests for the ``inputevents`` module types/classes and ``register_event``."""

import unittest

import _env  # noqa: F401

import inputevents


class TestEventTypes(unittest.TestCase):
    def test_type_constants_are_ints(self):
        for name in ("QUIT", "KEYDOWN", "KEYUP", "MOUSEMOTION", "MOUSEBUTTONDOWN"):
            self.assertIsInstance(getattr(inputevents, name), int)

    def test_filter_contains_known_types(self):
        self.assertIn(inputevents.KEYDOWN, inputevents.filter)
        self.assertIn(inputevents.MOUSEWHEEL, inputevents.filter)
        self.assertIn(inputevents.QUIT, inputevents.filter)

    def test_namedtuple_fields(self):
        self.assertEqual(inputevents.Key._fields, ("type", "name", "key", "mod", "scancode", "window"))
        self.assertEqual(
            inputevents.Motion._fields, ("type", "pos", "rel", "buttons", "touch", "window")
        )
        self.assertEqual(inputevents.Button._fields, ("type", "pos", "button", "touch", "window"))

    def test_key_namedtuple_roundtrip(self):
        ev = inputevents.Key(inputevents.KEYDOWN, "A", 65, 0, 0, None)
        self.assertEqual(ev.type, inputevents.KEYDOWN)
        self.assertEqual(ev.name, "A")
        self.assertEqual(ev.key, 65)


class TestCustomType(unittest.TestCase):
    def setUp(self):
        self._added_types = []
        self._added_classes = []

    def tearDown(self):
        # register_event() mutates the shared ``inputevents`` module; undo it so the
        # tests stay independent and idempotent within a single process.
        for name in self._added_types + self._added_classes:
            if hasattr(inputevents, name):
                delattr(inputevents, name)

    def _add_type(self, name, value):
        self._added_types.append(name)
        return name, value

    def _add_class(self, name):
        self._added_classes.append(name)
        return name

    def test_create_type_and_class(self):
        tname, tval = self._add_type("MYEVT", 0x9100)
        cname = self._add_class("Myevt")
        inputevents.register_event(types={tname: tval}, classes={cname: "type a b"})

        self.assertEqual(inputevents.MYEVT, 0x9100)
        instance = inputevents.Myevt(inputevents.MYEVT, 1, 2)
        self.assertEqual(instance.type, inputevents.MYEVT)
        self.assertEqual(instance.a, 1)
        self.assertEqual(instance.b, 2)

    def test_auto_allocated_value_uses_user_base(self):
        base = inputevents._USER_TYPE_BASE
        tname, _ = self._add_type("MYAUTO", 0)  # value 0/None -> auto allocate
        inputevents.register_event(types={tname: 0})
        self.assertEqual(inputevents.MYAUTO, base)
        self.assertEqual(inputevents._USER_TYPE_BASE, base + 1)

    def test_duplicate_type_raises(self):
        tname, tval = self._add_type("MYDUP", 0x9200)
        inputevents.register_event(types={tname: tval})
        with self.assertRaises(ValueError):
            inputevents.register_event(types={tname: tval})

    def test_duplicate_class_raises(self):
        cname = self._add_class("Mydupcls")
        inputevents.register_event(classes={cname: "type a"})
        with self.assertRaises(ValueError):
            inputevents.register_event(classes={cname: "type a"})


if __name__ == "__main__":
    unittest.main()
