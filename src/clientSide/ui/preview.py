"""Toolpath preview of the desktop app: the bed, the strokes in plot order and the travel moves."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QWheelEvent
from PySide6.QtWidgets import QGraphicsScene, QGraphicsView, QWidget

from clientSide.gcode import Conversion

BED_FILL = QColor("#1b1f26")
BED_EDGE = QColor("#3a414d")
GRID_MINOR = QColor(255, 255, 255, 14)
GRID_MAJOR = QColor(255, 255, 255, 34)
TRAVEL = QColor("#5b6472")
X_AXIS = QColor("#f85149")
Y_AXIS = QColor("#3fb950")
MARKER = QColor("#ff7b72")

# Distinct colours for groups whose SVG colour is unusable (black on dark, url, ...).
_FALLBACK = ["#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f", "#edc948", "#b07aa1", "#ff9da7"]


class PreviewView(QGraphicsView):
    """Machine coordinates, Y up. Scroll to zoom, drag to pan."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("preview")
        self.setScene(QGraphicsScene(self))
        self.setBackgroundBrush(QColor("#12151a"))
        # The overlay text is pinned to the viewport; repaint fully so panning doesn't smear it.
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.setFrameShape(QGraphicsView.Shape.NoFrame)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.scale(1, -1)  # machine Y points up
        self.show_travel = True
        self._bed = QRectF(0, 0, 100, 100)
        self._job: Conversion | None = None
        self._marker = None
        self.grid_step = 10.0

    def set_bed(self, width: float, height: float) -> None:
        """Change the bed size and refit."""
        bed = QRectF(0, 0, width, height)
        if bed != self._bed or not self.scene().items():
            self._bed = bed
            self._redraw(refit=True)

    def set_job(self, job: Conversion | None, refit: bool = False) -> None:
        """Show a job (None to clear)."""
        self._job = job
        self._redraw(refit)

    def set_tool_position(self, x: float | None, y: float | None) -> None:
        """Show where the machine currently is (work coordinates)."""
        if self._marker is not None:
            self.scene().removeItem(self._marker)
            self._marker = None
        if x is None or y is None:
            return
        r = max(self._bed.width(), self._bed.height()) / 100
        pen = QPen(MARKER, 2)
        pen.setCosmetic(True)
        fill = QColor(MARKER)
        fill.setAlpha(70)
        self._marker = self.scene().addEllipse(x - r, y - r, 2 * r, 2 * r, pen, QBrush(fill))
        self._marker.setZValue(10)

    def _redraw(self, refit: bool) -> None:
        """Rebuild the scene: bed, grid, axes, travel moves, strokes and head marker."""
        scene = self.scene()
        marker_pos = self._marker.rect().center() if self._marker is not None else None
        scene.clear()
        self._marker = None

        scene.addRect(self._bed, self._pen(BED_EDGE, 1), QBrush(BED_FILL))
        self._draw_grid()
        axis = max(self._bed.width(), self._bed.height()) / 12
        scene.addLine(0, 0, axis, 0, self._pen(X_AXIS, 2))  # +X
        scene.addLine(0, 0, 0, axis, self._pen(Y_AXIS, 2))  # +Y

        job = self._job
        if job is not None and job.toolpaths:
            colors = self._group_colors(job)
            if self.show_travel:
                travel = QPainterPath(QPointF(0, 0))
                for tp in job.toolpaths:
                    travel.lineTo(QPointF(*tp.points[0]))
                    travel.moveTo(QPointF(*tp.points[-1]))
                pen = self._pen(TRAVEL, 1)
                pen.setStyle(Qt.PenStyle.DashLine)
                scene.addPath(travel, pen)
            for tp in job.toolpaths:
                path = QPainterPath(QPointF(*tp.points[0]))
                for p in tp.points[1:]:
                    path.lineTo(QPointF(*p))
                pen = self._pen(colors[tp.group], 2)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                scene.addPath(path, pen)

        rect = self._bed.united(scene.itemsBoundingRect())
        pad = max(rect.width(), rect.height()) * 0.05
        scene.setSceneRect(rect.adjusted(-pad, -pad, pad, pad))
        if marker_pos is not None:
            self.set_tool_position(marker_pos.x(), marker_pos.y())
        if refit:
            self.fit()

    def _draw_grid(self) -> None:
        """Millimetre grid inside the bed: about 10–25 minor cells across, every 5th line brighter."""
        w, h = self._bed.width(), self._bed.height()
        span = max(w, h)
        minor = next((s for s in (0.1, 0.5, 1, 2, 5, 10, 20, 50, 100) if span / s <= 25), 100)
        for limit, horizontal in ((w, False), (h, True)):
            i = 1
            while i * minor < limit - 1e-9:
                v = i * minor
                pen = self._pen(GRID_MAJOR if i % 5 == 0 else GRID_MINOR, 1)
                if horizontal:
                    self.scene().addLine(0, v, w, v, pen)
                else:
                    self.scene().addLine(v, 0, v, h, pen)
                i += 1
        self.grid_step = minor

    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        """Viewport overlays: an empty-state hint and the grid scale."""
        painter.save()
        painter.resetTransform()
        vp = self.viewport().rect()
        font = QFont(self.font())
        if self._job is None:
            font.setPixelSize(15)
            painter.setFont(font)
            painter.setPen(QColor("#6b7380"))
            painter.drawText(vp, Qt.AlignmentFlag.AlignCenter, "Open an SVG design to preview the toolpath\n(File › Open SVG…, Ctrl+O)")
        font.setPixelSize(11)
        painter.setFont(font)
        painter.setPen(QColor("#6b7380"))
        label = f"grid {self.grid_step:g} mm  ·  bed {self._bed.width():g} × {self._bed.height():g} mm"
        painter.drawText(vp.adjusted(10, 8, -10, -8), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom, label)
        painter.restore()

    def _group_colors(self, job: Conversion) -> dict[str, QColor]:
        """A distinct, visible colour for each group."""
        background = BED_FILL
        colors: dict[str, QColor] = {}
        seen: list[str] = []
        for tp in job.toolpaths:
            if tp.group in colors:
                continue
            c = QColor(tp.color) if tp.color.startswith("#") else QColor()
            # Fall back to a palette colour if the SVG colour is invalid,
            # repeated across groups, or invisible against the background.
            if not c.isValid() or tp.color in seen or abs(c.lightness() - background.lightness()) < 60:
                c = QColor(_FALLBACK[len(colors) % len(_FALLBACK)])
            seen.append(tp.color)
            colors[tp.group] = c
        return colors

    @staticmethod
    def _pen(color: QColor, width: float) -> QPen:
        """A pen whose width stays constant at every zoom level."""
        pen = QPen(color, width)
        pen.setCosmetic(True)  # constant on-screen width at any zoom
        return pen

    def fit(self) -> None:
        """Zoom to show the whole scene."""
        self.fitInView(self.scene().sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def wheelEvent(self, event: QWheelEvent) -> None:
        """Zoom in or out about the pointer."""
        factor = 1.25 if event.angleDelta().y() > 0 else 0.8
        self.scale(factor, factor)
        self.viewport().update()  # repaint the overlay

    def resizeEvent(self, event) -> None:
        """Refit after resizing."""
        super().resizeEvent(event)
        self.fit()
