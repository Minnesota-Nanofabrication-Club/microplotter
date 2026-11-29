"""Camera dock of the desktop app: a camera attached to the computer, or a network stream.

Both kinds of source feed the same ``QVideoSink``, so the view, crosshair and
snapshot code are shared. Cameras use ``QCamera``; stream URLs (MJPEG over
HTTP, RTSP) use ``QMediaPlayer``.
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QImage, QPainter, QPaintEvent, QPen
from PySide6.QtMultimedia import (
    QCamera,
    QCameraDevice,
    QMediaCaptureSession,
    QMediaDevices,
    QMediaPlayer,
    QVideoFrame,
    QVideoSink,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from clientSide import config

STREAM = "stream"  # combo item data for the network-stream entry


class CameraView(QWidget):
    """Paints the latest frame letterboxed, with an optional centre crosshair."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._image = QImage()
        self._placeholder = "Camera off"
        self.crosshair = True
        self.setMinimumSize(240, 180)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def sizeHint(self) -> QSize:
        """Preferred size of the view."""
        return QSize(480, 360)

    @property
    def image(self) -> QImage:
        """The latest frame."""
        return self._image

    @Slot(QVideoFrame)
    def set_frame(self, frame: QVideoFrame) -> None:
        """Show a new video frame."""
        if frame.isValid():
            self._image = frame.toImage()
            self.update()

    def clear(self, placeholder: str) -> None:
        """Remove the image and show ``placeholder`` text."""
        self._image = QImage()
        self._placeholder = placeholder
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        """Paint the frame letterboxed, with the crosshair if enabled."""
        painter = QPainter(self)
        painter.fillRect(self.rect(), Qt.GlobalColor.black)
        if self._image.isNull():
            painter.setPen(QColor("#aaa"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._placeholder)
            return
        size = self._image.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        target = QRectF(
            (self.width() - size.width()) / 2, (self.height() - size.height()) / 2, size.width(), size.height()
        )
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawImage(target, self._image)
        if self.crosshair:
            painter.setPen(QPen(QColor(255, 60, 60, 200), 1))
            c = target.center()
            painter.drawLine(int(target.left()), int(c.y()), int(target.right()), int(c.y()))
            painter.drawLine(int(c.x()), int(target.top()), int(c.x()), int(target.bottom()))


class CameraPanel(QWidget):
    """Source selection, start/stop, crosshair and snapshot controls around a :class:`CameraView`."""

    status_message = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        self._sink = QVideoSink(self)
        self._session = QMediaCaptureSession(self)
        self._camera: QCamera | None = None
        self._player: QMediaPlayer | None = None

        self._devices = QMediaDevices(self)
        self._devices.videoInputsChanged.connect(self.refresh_sources)

        self.view = CameraView()
        self._sink.videoFrameChanged.connect(self.view.set_frame)

        self.source = QComboBox()
        self.source.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.source.currentIndexChanged.connect(self._source_changed)
        self.refresh_btn = QPushButton("↻")
        self.refresh_btn.setToolTip("Rescan cameras")
        self.refresh_btn.clicked.connect(self.refresh_sources)
        self.start_btn = QPushButton("Start")
        self.start_btn.clicked.connect(self.toggle)

        self.url = QLineEdit()
        self.url.setPlaceholderText("http://plotter.local:8080/stream  or  rtsp://…")
        self.url.returnPressed.connect(self.start)

        self.crosshair = QCheckBox("Crosshair")
        self.crosshair.setChecked(True)
        self.crosshair.toggled.connect(self._crosshair_toggled)
        self.snapshot_btn = QPushButton("Snapshot…")
        self.snapshot_btn.clicked.connect(self.save_snapshot)

        self.source.setToolTip("Choose a camera plugged into this computer, or a network stream from the plotter")
        self.start_btn.setToolTip("Start or stop the live view")
        self.url.setToolTip("Address of the plotter's video stream (MJPEG over HTTP, or RTSP)")
        self.crosshair.setToolTip("Show a crosshair at the image centre to line the head up")
        self.snapshot_btn.setToolTip("Save the current frame as an image")

        row = QHBoxLayout()
        row.addWidget(self.source, 1)
        row.addWidget(self.refresh_btn)
        row.addWidget(self.start_btn)
        tools = QHBoxLayout()
        tools.addWidget(self.crosshair)
        tools.addStretch(1)
        tools.addWidget(self.snapshot_btn)

        layout = QVBoxLayout(self)
        layout.addLayout(row)
        layout.addWidget(self.url)
        layout.addWidget(self.view, 1)
        layout.addLayout(tools)

        s = config.settings()
        self.url.setText(s.value("camera/url", "", str))
        self.refresh_sources()
        saved = s.value("camera/source", "", str)
        index = self.source.findData(saved) if saved else -1
        if index >= 0:
            self.source.setCurrentIndex(index)
        self._update_enabled()

    @property
    def running(self) -> bool:
        """True while a camera or stream is playing."""
        return self._camera is not None or self._player is not None

    def shutdown(self) -> None:
        """Release the camera before the window closes."""
        self.stop()

    @Slot()
    def refresh_sources(self) -> None:
        """Rebuild the source list, keeping the current choice; releases a camera that was unplugged."""
        current = self.source.currentData()
        self.source.blockSignals(True)
        self.source.clear()
        for device in QMediaDevices.videoInputs():
            self.source.addItem(device.description(), _device_key(device))
        self.source.addItem("Network stream (URL)", STREAM)
        index = self.source.findData(current) if current else -1
        if index < 0:  # prefer the system default camera
            default = _device_key(QMediaDevices.defaultVideoInput())
            index = max(self.source.findData(default), 0)
        self.source.setCurrentIndex(index)
        self.source.blockSignals(False)
        # The active camera was unplugged: release it.
        if self._camera is not None and self.source.findData(_device_key(self._camera.cameraDevice())) < 0:
            self.stop()
            self.status_message.emit("Camera disconnected")
        self._update_enabled()

    @Slot()
    def toggle(self) -> None:
        """Start or stop the live view."""
        if self.running:
            self.stop()
        else:
            self.start()

    @Slot()
    def start(self) -> None:
        """Start the selected camera or stream URL, remembering the choice."""
        self.stop()
        key = self.source.currentData()
        s = config.settings()
        s.setValue("camera/source", key or "")
        if key == STREAM:
            url = self.url.text().strip()
            if not url:
                self.status_message.emit("Enter a stream URL first")
                return
            s.setValue("camera/url", url)
            self._start_stream(QUrl.fromUserInput(url))
        else:
            device = next((d for d in QMediaDevices.videoInputs() if _device_key(d) == key), None)
            if device is None:
                self.status_message.emit("No camera selected")
                return
            self._start_camera(device)
        self._update_enabled()

    @Slot()
    def stop(self) -> None:
        """Stop and release the current source."""
        if self._camera is not None:
            self._camera.stop()
            self._session.setCamera(None)
            self._session.setVideoOutput(None)
            self._camera.deleteLater()
            self._camera = None
        if self._player is not None:
            self._player.stop()
            self._player.deleteLater()
            self._player = None
        self.view.clear("Camera off")
        self._update_enabled()

    @Slot()
    def save_snapshot(self) -> None:
        """Save the current frame as an image file."""
        image = self.view.image.copy()
        if image.isNull():
            self.status_message.emit("No camera frame to save")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save snapshot", "snapshot.png", "Images (*.png *.jpg)")
        if not path:
            return
        if image.save(path):
            self.status_message.emit(f"Saved snapshot {path}")
        else:
            self.status_message.emit(f"Could not save snapshot to {path}")

    def _start_camera(self, device: QCameraDevice) -> None:
        """Start a local camera."""
        camera = QCamera(device, self)
        camera.errorOccurred.connect(lambda _err, msg: self._failed(f"Camera: {msg}"))
        self._session.setCamera(camera)
        self._session.setVideoSink(self._sink)
        self._camera = camera
        self.view.clear("Starting camera…")
        camera.start()
        self.status_message.emit(f"Camera: {device.description()}")

    def _start_stream(self, url: QUrl) -> None:
        """Start playing a stream URL."""
        player = QMediaPlayer(self)
        player.setVideoSink(self._sink)
        player.errorOccurred.connect(lambda _err, msg: self._failed(f"Stream: {msg}"))
        player.setSource(url)
        self._player = player
        self.view.clear("Connecting to stream…")
        player.play()
        self.status_message.emit(f"Stream: {url.toString()}")

    def _failed(self, message: str) -> None:
        """Stop and show an error."""
        self.stop()
        self.view.clear(message)
        self.status_message.emit(f"Error: {message}")

    @Slot(int)
    def _source_changed(self, _index: int) -> None:
        """Switch a running view to the newly selected source."""
        if self.running:
            self.start()  # switch the live view to the newly chosen source
        self._update_enabled()

    @Slot(bool)
    def _crosshair_toggled(self, on: bool) -> None:
        """Show or hide the crosshair."""
        self.view.crosshair = on
        self.view.update()

    def _update_enabled(self) -> None:
        """Update button labels and enabled states."""
        self.url.setVisible(self.source.currentData() == STREAM)
        self.start_btn.setText("Stop" if self.running else "Start")
        self.snapshot_btn.setEnabled(self.running)


def _device_key(device: QCameraDevice) -> str:
    """Stable identifier for a camera, used in the combo box and QSettings."""
    return bytes(device.id().data()).decode(errors="replace")
