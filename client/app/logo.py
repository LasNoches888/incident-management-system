"""Логотип приложения: щит с восклицательным знаком на синем фоне (рисуется кодом, отдельных файлов не нужно)."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPixmap

BLUE = "#2f6df6"


def make_logo(size=96):
    ratio = 2                                            # рисуем в двойном разрешении, чтобы края были гладкими
    pix = QPixmap(size * ratio, size * ratio)
    pix.setDevicePixelRatio(ratio)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)

    p.setBrush(QColor(BLUE))
    p.drawRoundedRect(QRectF(0, 0, size, size), size * 0.24, size * 0.24)

    s = size
    shield = QPainterPath()
    shield.moveTo(s * 0.50, s * 0.16)
    shield.lineTo(s * 0.78, s * 0.27)
    shield.lineTo(s * 0.78, s * 0.50)
    shield.cubicTo(s * 0.78, s * 0.68, s * 0.64, s * 0.80, s * 0.50, s * 0.86)
    shield.cubicTo(s * 0.36, s * 0.80, s * 0.22, s * 0.68, s * 0.22, s * 0.50)
    shield.lineTo(s * 0.22, s * 0.27)
    shield.closeSubpath()
    p.setBrush(QColor("white"))
    p.drawPath(shield)

    p.setBrush(QColor(BLUE))
    p.drawRoundedRect(QRectF(s * 0.465, s * 0.32, s * 0.07, s * 0.27), s * 0.035, s * 0.035)
    p.drawEllipse(QPointF(s * 0.50, s * 0.67), s * 0.045, s * 0.045)
    p.end()
    return pix
