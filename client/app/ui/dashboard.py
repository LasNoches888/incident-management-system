"""Дашборд: ключевые показатели, графики, последние алерты и инциденты, требующие внимания."""
from datetime import datetime, timedelta, timezone

from PySide6.QtCharts import (QBarCategoryAxis, QBarSeries, QBarSet, QChart, QChartView, QDateTimeAxis,
                              QLineSeries, QPieSeries, QStackedBarSeries, QValueAxis)
from PySide6.QtCore import QDateTime, QMargins, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from .. import theme
from .common import BasePage, KpiCard, SqlTable

SQL_KPI = "SELECT * FROM v_dashboard_kpi"
SQL_HOURLY = "SELECT hour, source_type, alerts FROM v_alerts_hourly ORDER BY hour"
SQL_STATUS = "SELECT status, count(*) FROM v_incident_board GROUP BY status"
SQL_SEV_OPEN = ("SELECT severity, count(*) FROM v_incident_board "
                "WHERE status IN ('new','assigned','in_progress') GROUP BY severity")
SQL_ALERTS = ("SELECT fired_at, source_type, host, alert_name, severity "
              "FROM v_alerts_feed ORDER BY fired_at DESC LIMIT 12")
SQL_ATTENTION = ("SELECT incident_id, title, severity, status, sla_state "
                 "FROM v_incident_board WHERE status IN ('new','assigned','in_progress') "
                 "ORDER BY (sla_state = 'breached') DESC, "
                 "CASE severity WHEN 'critical' THEN 1 WHEN 'high' THEN 2 WHEN 'medium' THEN 3 ELSE 4 END, created_at "
                 "LIMIT 12")


def make_chart_view(title):
    chart = QChart()
    chart.setTitle(title)
    chart.legend().setVisible(True)
    chart.legend().setAlignment(Qt.AlignmentFlag.AlignBottom)
    chart.setAnimationOptions(QChart.AnimationOption.NoAnimation)
    chart.setBackgroundRoundness(10)
    chart.setTitleBrush(QBrush(QColor("#18263a")))
    chart.setTitleFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
    chart.setMargins(QMargins(6, 6, 6, 6))
    view = QChartView(chart)
    view.setBackgroundBrush(QBrush(QColor("#f1f5fa")))
    view.setRenderHint(QPainter.RenderHint.Antialiasing)
    view.setMinimumHeight(260)
    return view


def set_bars(chart, categories, series_defs, stacked=False, angle=0):
    """series_defs: [(название, цвет, [значения])]"""
    chart.removeAllSeries()
    for axis in list(chart.axes()):
        chart.removeAxis(axis)
    series = QStackedBarSeries() if stacked else QBarSeries()
    top = 1.0
    for name, color, values in series_defs:
        bar = QBarSet(name)
        bar.setColor(QColor(color))
        bar.append([float(v) for v in values])
        series.append(bar)
    if stacked:
        top = max([sum(vals) for vals in zip(*[v for _, _, v in series_defs])] or [1])
    else:
        top = max([max(v or [0]) for _, _, v in series_defs] or [1])
    chart.addSeries(series)
    x_axis = QBarCategoryAxis()
    x_axis.append(categories)
    x_axis.setLabelsFont(QFont("Segoe UI", 7))
    if angle:
        x_axis.setLabelsAngle(angle)
    chart.addAxis(x_axis, Qt.AlignmentFlag.AlignBottom)
    series.attachAxis(x_axis)
    y_axis = QValueAxis()
    y_axis.setLabelFormat("%d")
    y_axis.setRange(0, max(1.0, float(top)))
    y_axis.applyNiceNumbers()
    chart.addAxis(y_axis, Qt.AlignmentFlag.AlignLeft)
    series.attachAxis(y_axis)


def set_time_lines(chart, hours, series_defs):
    """Линейный график по часам: series_defs = [(название, цвет, [значения по часам])], ось X — время."""
    chart.removeAllSeries()
    for axis in list(chart.axes()):
        chart.removeAxis(axis)
    x_axis = QDateTimeAxis()
    x_axis.setFormat("HH:mm")
    x_axis.setTickCount(7)
    y_axis = QValueAxis()
    y_axis.setLabelFormat("%d")
    top = 1.0
    chart.addAxis(x_axis, Qt.AlignmentFlag.AlignBottom)
    chart.addAxis(y_axis, Qt.AlignmentFlag.AlignLeft)
    for name, color, values in series_defs:
        line = QLineSeries()
        line.setName(name)
        pen = line.pen()
        pen.setColor(QColor(color))
        pen.setWidth(2)
        line.setPen(pen)
        for hour, value in zip(hours, values):
            line.append(hour.timestamp() * 1000.0, float(value))
        top = max(top, float(max(values or [0])))
        chart.addSeries(line)
        line.attachAxis(x_axis)
        line.attachAxis(y_axis)
    x_axis.setRange(QDateTime.fromMSecsSinceEpoch(int(hours[0].timestamp() * 1000)),
                    QDateTime.fromMSecsSinceEpoch(int(hours[-1].timestamp() * 1000)))
    y_axis.setRange(0, top)
    y_axis.applyNiceNumbers()


def set_pie(chart, items):
    """items: [(подпись, значение, цвет)]"""
    chart.removeAllSeries()
    series = QPieSeries()
    for label, value, color in items:
        if value > 0:
            piece = series.append(f"{value}  {label}", float(value))
            piece.setBrush(QBrush(QColor(color)))
            piece.setLabelVisible(False)
    series.setHoleSize(0.35)
    chart.addSeries(series)
    chart.legend().setAlignment(Qt.AlignmentFlag.AlignRight)
    chart.legend().setFont(QFont("Segoe UI", 8))


class DashboardPage(BasePage):
    title = "Обзор мониторинга"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.cards = {
            "open_incidents": KpiCard("Открытые инциденты", "#2f6df6"),
            "critical_open": KpiCard("Критические", "#b42318"),
            "breached_open": KpiCard("Просрочено по SLA", "#a14808"),
            "unassigned": KpiCard("Ждут назначения", "#7b1fa2"),
            "firing_alerts": KpiCard("Активные алерты", "#a73431"),
            "alerts_last_hour": KpiCard("Алертов за час", "#087568"),
            "sla_compliance_30d": KpiCard("SLA за 30 дней, %", "#2e7d32"),
        }
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(10)
        for card in self.cards.values():
            kpi_row.addWidget(card, 1)

        self.hourly_view = make_chart_view("Алерты за 24 часа")
        self.status_view = make_chart_view("Инциденты по статусам")
        self.severity_view = make_chart_view("По критичности")
        charts = QGridLayout()
        charts.setSpacing(10)
        charts.addWidget(self.hourly_view, 0, 0)
        charts.addWidget(self.status_view, 0, 1)
        charts.addWidget(self.severity_view, 0, 2)
        charts.setColumnStretch(0, 3)
        charts.setColumnStretch(1, 2)
        charts.setColumnStretch(2, 2)

        self.alerts = SqlTable(theme.ALERT_MAPS)
        self.attention = SqlTable(theme.INCIDENT_MAPS, key="incident_id")
        for table in (self.alerts, self.attention):
            table.setMinimumHeight(230)
        lists = QHBoxLayout()
        lists.setSpacing(10)
        for caption, table in (("Последние алерты", self.alerts), ("Требуют внимания", self.attention)):
            box = QVBoxLayout()
            label = QLabel(caption)
            label.setObjectName("sectionTitle")
            box.addWidget(label)
            box.addWidget(table)
            lists.addLayout(box)

        body = QWidget()
        body.setObjectName("page")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(12)
        layout.addLayout(kpi_row)
        layout.addLayout(charts)
        layout.addLayout(lists)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(body)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

    def refresh(self):
        db = self.db

        def work():
            return {
                "kpi": db.query(SQL_KPI), "hourly": db.query(SQL_HOURLY), "status": db.query(SQL_STATUS),
                "sev": db.query(SQL_SEV_OPEN), "alerts": db.query(SQL_ALERTS), "attention": db.query(SQL_ATTENTION),
            }

        self.run(work, self._show)

    def _show(self, data):
        cols, rows = data["kpi"]
        if rows:
            kpi = dict(zip(cols, rows[0]))
            for key, card in self.cards.items():
                value = kpi.get(key)
                if key == "sla_compliance_30d":
                    card.set_value("—" if value is None else f"{float(value):.1f}")
                else:
                    card.set_value(value, alert=(key in ("critical_open", "breached_open") and bool(value)))

        # алерты по часам (последние 24 часа, ось — локальное время)
        now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        hours = [now - timedelta(hours=i) for i in range(23, -1, -1)]
        counts = {"zabbix": {}, "prometheus": {}}
        for hour, source_type, n in data["hourly"][1]:
            counts.setdefault(source_type, {})[hour.astimezone(timezone.utc)] = n
        set_time_lines(self.hourly_view.chart(), hours,
                       [("Zabbix", theme.CHART_COLORS["zabbix"], [counts["zabbix"].get(h, 0) for h in hours]),
                        ("Prometheus", theme.CHART_COLORS["prometheus"], [counts["prometheus"].get(h, 0) for h in hours])])

        status_n = dict(data["status"][1])
        set_pie(self.status_view.chart(),
                [(theme.INCIDENT_STATUS_RU[s], status_n.get(s, 0), theme.CHART_COLORS[s])
                 for s in ("new", "assigned", "in_progress", "resolved", "closed")])

        sev_n = dict(data["sev"][1])
        order = ("critical", "high", "medium", "low")
        short = {"critical": "Крит.", "high": "Высок.", "medium": "Средн.", "low": "Низк."}
        set_bars(self.severity_view.chart(), [short[s] for s in order],
                 [("Открыто", "#2f6df6", [sev_n.get(s, 0) for s in order])])
        self.severity_view.chart().legend().setVisible(False)

        self.alerts.load(*data["alerts"])
        self.attention.load(*data["attention"])
        self.info("Обновлено " + datetime.now().strftime("%H:%M:%S"))
