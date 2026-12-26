"""Reads the uConsole's built-in gamepad (/dev/input/js0) for Mesh Commander.

Stock uConsole keyboard firmware sends HID buttons X=1, A=2, B=3, Y=4, which the
Linux joystick API numbers from 0 (X=0, A=1, B=2, Y=3). The D-pad is axes 0 (X)
and 1 (Y). Emits Qt signals so the GUI can react.
"""
from __future__ import annotations

import os
import struct
import threading

from PyQt6.QtCore import QObject, pyqtSignal

JS_EVENT = struct.Struct("IhBB")   # time (ms), value, type, number
JS_BUTTON, JS_AXIS, JS_INIT = 0x01, 0x02, 0x80
BUTTONS = {0: "X", 1: "A", 2: "B", 3: "Y"}


class Gamepad(QObject):
    button = pyqtSignal(str)          # "A", "B", "X", "Y" on press
    axis = pyqtSignal(int, int)       # dx, dy in -1/0/1 (D-pad)

    def __init__(self, device: str = "/dev/input/js0") -> None:
        super().__init__()
        self.device = device
        self.dx = self.dy = 0
        if os.access(device, os.R_OK):
            threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        try:
            with open(self.device, "rb") as f:
                while True:
                    data = f.read(JS_EVENT.size)
                    if len(data) < JS_EVENT.size:
                        return
                    _t, value, kind, number = JS_EVENT.unpack(data)
                    if kind & JS_INIT:
                        continue
                    if kind == JS_BUTTON and value == 1 and number in BUTTONS:
                        self.button.emit(BUTTONS[number])
                    elif kind == JS_AXIS and number in (0, 1):
                        step = 0 if abs(value) < 8000 else (1 if value > 0 else -1)
                        if number == 0:
                            self.dx = step
                        else:
                            self.dy = step
                        self.axis.emit(self.dx, self.dy)
        except OSError:
            return
