"""Display-rate animations.

Qt's stock animations tick every 16 ms, i.e. at 60 frames per second, no
matter how fast the screen is.  On a 120 or 144 Hz display that looks
noticeably less fluid than the rest of the desktop.  ``Tween`` is a small
drop-in for the parts of ``QVariantAnimation`` the app uses: it ticks at the
screen's refresh rate with a precise timer and computes every frame from the
real elapsed time, so a late frame never slows the motion down.
"""
from __future__ import annotations

from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QElapsedTimer, QObject, QTimer, Qt, Signal
from PySide6.QtGui import QGuiApplication


def frame_interval():
    """Milliseconds between frames on the fastest connected screen (60–240 Hz)."""
    rate = 60.0
    app = QGuiApplication.instance()
    if app is not None:
        for screen in QGuiApplication.screens():
            try:
                rate = max(rate, float(screen.refreshRate() or 0))
            except Exception:
                pass
    rate = max(60.0, min(240.0, rate))
    return max(4, int(1000 / rate))


class Tween(QObject):
    """Animate a float from ``start`` to ``end`` at the display's refresh rate."""
    valueChanged = Signal(float)
    finished = Signal()
    Running = QAbstractAnimation.State.Running
    Stopped = QAbstractAnimation.State.Stopped

    def __init__(self, parent=None, duration=200, easing=QEasingCurve.OutCubic):
        super().__init__(parent)
        self._duration = int(duration)
        self._curve = QEasingCurve(easing)
        self._start = 0.0
        self._end = 1.0
        self._value = 0.0
        self._clock = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self._tick)

    # QVariantAnimation-compatible surface -------------------------------
    def setDuration(self, ms):
        self._duration = max(1, int(ms))

    def duration(self):
        return self._duration

    def setEasingCurve(self, easing):
        self._curve = QEasingCurve(easing)

    def setStartValue(self, value):
        self._start = float(value)

    def setEndValue(self, value):
        self._end = float(value)

    def startValue(self):
        return self._start

    def endValue(self):
        return self._end

    def currentValue(self):
        return self._value

    def state(self):
        return self.Running if self._timer.isActive() else self.Stopped

    def start(self):
        self._timer.setInterval(frame_interval())
        self._clock.start()
        self._value = self._start
        self._timer.start()
        self.valueChanged.emit(self._value)

    def stop(self):
        self._timer.stop()

    def setCurrentTime(self, ms):
        """Jump to a point in time; jumping to the end finishes the animation."""
        progress = min(1.0, max(0.0, ms / self._duration))
        self._apply(progress)
        if progress >= 1.0 and self._timer.isActive():
            self._timer.stop()
            self.finished.emit()

    # ---------------------------------------------------------------------
    def _apply(self, progress):
        self._value = self._start + (self._end - self._start) * self._curve.valueForProgress(progress)
        self.valueChanged.emit(self._value)

    def _tick(self):
        progress = min(1.0, self._clock.elapsed() / self._duration)
        self._apply(progress)
        if progress >= 1.0:
            self._timer.stop()
            self.finished.emit()
