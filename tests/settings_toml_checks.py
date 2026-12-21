# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""How a MicroPython board reads ``settings.toml``, runnable on CPython and unix MicroPython.

    python tests/settings_toml_checks.py           # from the repo root, or
    micropython tests/settings_toml_checks.py

The file is a scratch file in the temp folder and ``os`` is a stand-in with
no ``environ`` or ``getenv``, as on a board. Prints ``OK`` at the end; any
failed check raises.
"""

import os
import sys

try:
    _here = __file__
except NameError:  # pragma: no cover
    _here = sys.argv[0]
_sep = "\\" if "\\" in _here else "/"
_dir = _here.rsplit(_sep, 1)[0] if _sep in _here else "."
sys.path.insert(0, _dir + _sep + ".." + _sep + "lib")

import boarddev  # noqa: E402

_TMP = os.getenv("TMPDIR") or "/tmp"
PATH = _TMP + "/omnipython-settings-lookup-check.toml"

SAMPLE = (
    b"# comment\n"
    b'name = "hello world"\n'
    b"num = 7\n"
    b"hexnum = 0x7f # comment\n"
    b'esc = "tab\\tquote\\"slash\\\\ \\u00c1 \\U000000c1"\n'
    b'hash = "a # b"\n'
    b'tail = "a"   # comment\n'
    b"bare = some words # comment\n"
    b"  indented   =   1\n"
    b"k10 = 10\n"
    b"k1 = 1\n"
    b"dup = first\n"
    b"dup = second\n"
    b"[section]\n"
    b"after = 2\n"
)


def check(cond, what):
    if not cond:
        raise AssertionError(what)


def remove():
    try:
        os.remove(PATH)
    except OSError:
        pass


def write(data):
    with open(PATH, "wb") as f:
        f.write(data)


def get(key, data=None):
    if data is not None:
        write(data)
    return boarddev._settings_get(key)


class Logs:
    """Collect what boarddev.log gets, as (source, message)."""

    def __init__(self):
        self.lines = []

    def __enter__(self):
        self.previous = boarddev.set_log(lambda source, message, exc: self.lines.append((source, message)))
        return self.lines

    def __exit__(self, *exc):
        boarddev.set_log(self.previous)


def test_values():
    write(SAMPLE)
    check(get("name") == "hello world", "a string")
    check(get("num") == "7", "an integer comes back as its text, as os.getenv gives it")
    check(get("hexnum") == "0x7f", "the other integer forms too, comment cut")
    check(get("esc") == 'tab\tquote"slash\\ \u00c1 \u00c1', "escapes: %r" % get("esc"))
    check(get("hash") == "a # b", "a # inside a string is text")
    check(get("tail") == "a", "a comment after a string")
    check(get("bare") == "some words", "a bare value, comment cut, trailing space cut")
    check(get("indented") == "1", "leading and surrounding spaces")
    check(get("k1") == "1" and get("k10") == "10", "k1 is not k10")
    check(get("dup") == "first", "the first line for a key wins")
    check(get("after") is None, "nothing after the first [table]")
    check(get("section") is None and get("missing") is None, "an unset key")
    check(get("comment") is None, "a comment is not a key")


def test_line_endings():
    check(get("a", b'a = "x"\r\nb = 5\r\nc = bare words  \r\n') == "x", "CRLF after a string")
    check(get("b") == "5" and get("c") == "bare words", "CRLF after bare values")
    check(get("last", b"last = 3") == "3", "no newline at the end of the file")
    check(get("last", b'last = "abc"') == "abc", "a string with no newline at the end")
    check(get("x", b"") is None, "an empty file")


def test_missing_file():
    remove()
    with Logs() as lines:
        check(boarddev._settings_get("name") is None, "no file, no value")
    check(lines == [], "a missing file is quiet: %r" % (lines,))


def test_malformed():
    secret = "hunter2"
    data = (
        b'unterminated = "' + secret.encode() + b"\n"
        b'trailing = "' + secret.encode() + b'" junk\n'
        b"empty =\n"
        b'short = "\\u12"\n'
        b"loose " + secret.encode() + b" line\n"
        b"ok = 1\n"
    )
    boarddev._bad_lines.clear()
    write(data)
    with Logs() as lines:
        check(boarddev._settings_get("ok") == "1", "a good line after the loose one")
        check(boarddev._settings_get("ok") == "1", "and again")
        check(boarddev._settings_get("unterminated") is None, "an unterminated string")
        check(boarddev._settings_get("unterminated") is None, "and again")
        check(boarddev._settings_get("trailing") is None, "text after the closing quote")
        check(boarddev._settings_get("empty") is None, "no value")
        check(boarddev._settings_get("short") is None, "a short \\u escape")
    text = " | ".join(m for _, m in lines)
    check(len(lines) == 5, "each bad line once, however often it's read: %s" % text)
    for number in (1, 2, 3, 4, 5):
        check(("line %d " % number) in text, "line %d named: %s" % (number, text))
    check(PATH in text, "the path is named")
    check(secret not in text and "junk" not in text, "no line text in the log: %s" % text)
    with Logs() as lines:
        boarddev._settings_get("ok")
    check(lines == [], "nothing again")
    # A bad value ends the search, as in CircuitPython.
    check(get("b", b'b = "x" y\nb = 2\n') is None, "a bad first line isn't skipped for a later one")


def test_unreadable():
    boarddev._bad_lines.clear()
    saved = boarddev._settings_path
    boarddev._settings_path = lambda: _TMP  # a folder, not a file
    try:
        with Logs() as lines:
            check(boarddev._settings_get("name") is None, "no value")
            check(boarddev._settings_get("name") is None, "no value")
    finally:
        boarddev._settings_path = saved
    check(len(lines) == 1 and _TMP in lines[0][1], "a read error is logged once: %r" % (lines,))


class _Os:
    """What a board's ``os`` module has: neither environ nor getenv."""


def test_env_readers():
    write(SAMPLE)
    real = sys.modules.get("os")  # a built-in module isn't in the table on every port
    sys.modules["os"] = _Os()
    try:
        check(boarddev.env_get("name") == "hello world", "env_get reads the file")
        check(boarddev.env_int("num", 0) == 7, "env_int")
        check(boarddev.env_int("name", 5) == 5, "env_int of text is the default")
        check(boarddev.env_float("num", 0.0) == 7.0, "env_float")
        check(boarddev.env_bool("k1") is True, "env_bool")
        check(boarddev.env_get("missing", "x") == "x", "the default")
        boarddev.env_set("name", "override")
        check(boarddev.env_get("name") == "override", "env_set wins over the file")
        boarddev._overrides.pop("name")
        check(boarddev.env_get("name") == "hello world", "and the file is back when it's gone")
        _Os.getenv = staticmethod(lambda key: None)
        check(boarddev.env_get("name") is None, "a getenv that answers means no file read")
    finally:
        if real is None:
            del sys.modules["os"]
        else:
            sys.modules["os"] = real


def test_other_encoding():
    boarddev._bad_lines.clear()
    with Logs() as lines:
        check(get("a", b"# caf\xe9\nb = caf\xe9\na = 1\n") == "1", "a Latin-1 comment doesn't hide later keys")
        check(lines == [], "nor is it logged: %r" % (lines,))
        check(get("b") is None, "a value that isn't UTF-8")
    check(len(lines) == 1 and "line 2 " in lines[0][1], "is logged by its line number: %r" % (lines,))


def test_drive():
    check(boarddev._settings_path("rp2") == "/settings.toml", "the board's root: %r" % boarddev._settings_path("rp2"))
    for port in ("pyboard", "mimxrt", "nrf", "alif", "renesas-ra", "zephyr"):
        check(boarddev._settings_path(port) == "/flash/settings.toml", "%s mounts /flash" % port)
        check(boarddev._name_file(port) == "/flash/omnipython.json", "%s keeps the name there too" % port)
    check(boarddev._name_file("esp32") == "/omnipython.json", "the others keep it at the root")


def main():
    saved = boarddev._settings_path
    boarddev._settings_path = lambda: PATH
    try:
        test_values()
        test_line_endings()
        test_missing_file()
        test_malformed()
        test_other_encoding()
        test_env_readers()
    finally:
        boarddev._settings_path = saved
        remove()
    test_unreadable()
    test_drive()
    print("OK")


main()
