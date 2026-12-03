touch_drivers
=============
Drivers for touch screens.

Canonical duck-type method: ``read_points()`` → ``()`` when up, else a
sequence of ``(x, y[, size, id])`` tuples (never a bare ``(x, y)`` for a
single contact — wrap as ``((x, y),)``). A chip that reports several fingers
gives each its id in the fourth place, and its board config sets
``touch_fingers`` to how many it reports at once.

``board_config`` wires ``appdev.App(touch_read=touch.read_points, …)``. Legacy
per-board multi→single collapse helpers are being removed.
