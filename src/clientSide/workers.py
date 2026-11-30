"""Background work for the Qt desktop app.

Qt widgets may only be used from the GUI thread, so serial I/O runs in a
QObject moved to a QThread that reports back through signals.
"""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from backend.machine.grbl_protocol import Grbl, GrblError, GrblStatus, StreamCancelled


class MachineWorker(QObject):
    """Owns the GRBL connection; lives on its own QThread.

    Slots (``open_port``, ``send_command``, ``run_job``...) must be invoked
    through queued signal connections so they run on the worker thread.
    ``feed_hold``, ``resume``, ``stop`` and ``jog_cancel`` are real-time
    commands and are safe to call directly from the GUI thread, even mid-job.
    """

    connected = Signal(str)  # GRBL banner
    disconnected = Signal()
    status = Signal(object)  # GrblStatus
    message = Signal(str)
    progress = Signal(int, int)  # lines acknowledged, total
    job_started = Signal()
    job_finished = Signal(bool, str)  # completed?, summary
    failed = Signal(str)
    busy = Signal(bool)  # a blocking command or job is running

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._grbl: Grbl | None = None
        self._stop = threading.Event()
        self._streaming = False
        self._poll_timer: QTimer | None = None

    @Slot(str, int)
    def open_port(self, port: str, baudrate: int) -> None:
        """Connect to GRBL on ``port`` and start status polling."""
        self.close_port()
        grbl = Grbl(port, baudrate, on_status=self.status.emit, on_message=self.message.emit)
        self.busy.emit(True)
        try:
            banner = grbl.open()
        except GrblError as exc:
            self.failed.emit(str(exc))
            return
        finally:
            self.busy.emit(False)
        self._grbl = grbl
        if self._poll_timer is None:  # created here so it belongs to this thread
            self._poll_timer = QTimer(self)
            self._poll_timer.setInterval(250)
            self._poll_timer.timeout.connect(self._poll)
        self._poll_timer.start()
        self.connected.emit(banner)

    @Slot()
    def close_port(self) -> None:
        """Stop polling and close the connection."""
        if self._poll_timer is not None:
            self._poll_timer.stop()
        if self._grbl is not None:
            self._grbl.close()
            self._grbl = None
            self.disconnected.emit()

    @Slot()
    def _poll(self) -> None:
        """Request and read a status report while idle."""
        if self._grbl is None:
            return
        try:
            self._grbl.request_status()
            self._grbl.poll()
        except Exception as exc:  # cable pulled, port vanished
            self.failed.emit(f"connection lost: {exc}")
            self.close_port()

    @Slot(str)
    def send_command(self, line: str) -> None:
        """Send one line and report the replies; homing gets a two-minute timeout."""
        if self._grbl is None:
            self.failed.emit("not connected")
            return
        timeout = 120.0 if line.strip().upper() == "$H" else 10.0
        self.busy.emit(True)
        try:
            for reply in self._grbl.command(line, timeout=timeout):
                self.message.emit(reply)
            self.message.emit(f"{line.strip()}: ok")
        except GrblError as exc:
            self.failed.emit(str(exc))
        finally:
            self.busy.emit(False)

    @Slot(list)
    def run_job(self, lines: list[str]) -> None:
        """Stream a program and report progress and the result."""
        if self._grbl is None:
            self.failed.emit("not connected")
            return
        self._stop.clear()
        if self._poll_timer is not None:
            self._poll_timer.stop()  # the stream loop polls status itself
        self._streaming = True
        self.busy.emit(True)
        self.job_started.emit()
        try:
            self._grbl.stream(lines, progress=self.progress.emit, stop=self._stop)
        except StreamCancelled as exc:
            self.job_finished.emit(False, f"Job stopped ({exc})")
        except GrblError as exc:
            self.job_finished.emit(False, f"Job failed: {exc}")
        except Exception as exc:
            self.job_finished.emit(False, f"Job failed: {exc}")
        else:
            self.job_finished.emit(True, "Job complete")
        finally:
            self._streaming = False
            self.busy.emit(False)
            if self._poll_timer is not None and self._grbl is not None:
                self._poll_timer.start()

    def feed_hold(self) -> None:
        """Feed hold (real-time)."""
        self._realtime("feed_hold")

    def resume(self) -> None:
        """Cycle start (real-time)."""
        self._realtime("resume")

    def stop(self) -> None:
        """Stop a running job; when idle, soft-reset (also turns the piezo off)."""
        if self._streaming:
            self._stop.set()  # the stream loop does feed hold → soft reset
        else:
            self._realtime("soft_reset")

    def soft_reset(self) -> None:
        """Soft reset (real-time)."""
        self._realtime("soft_reset")

    def jog_cancel(self) -> None:
        """Jog cancel (real-time)."""
        self._realtime("jog_cancel")

    def _realtime(self, name: str) -> None:
        """Call a real-time method on the connection, reporting errors."""
        grbl = self._grbl
        if grbl is None:
            return
        try:
            getattr(grbl, name)()
        except Exception as exc:
            self.failed.emit(str(exc))

    @property
    def last_status(self) -> GrblStatus | None:
        """The most recent status report, or None."""
        return self._grbl.status if self._grbl else None
