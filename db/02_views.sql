-- =====================================================================
--  02_views.sql — представления (вся «производная» информация считается здесь)
-- =====================================================================

-- ---------------------------------------------------------------------
-- Доска инцидентов: SLA-дедлайны и признаки нарушения вычисляются на лету
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW v_incident_board AS
SELECT b.*,
       CASE
           WHEN b.response_breached OR b.resolve_breached THEN 'breached'
           WHEN b.status IN ('resolved', 'closed')        THEN 'ok'
           WHEN now() > b.created_at + (b.resolve_deadline - b.created_at) * 0.8 THEN 'warning'
           ELSE 'ok'
       END AS sla_state
FROM (
    SELECT i.incident_id,
           i.title,
           i.host,
           p.severity,
           i.status,
           i.created_at,
           i.created_at + make_interval(mins => p.response_minutes) AS response_deadline,
           i.created_at + make_interval(mins => p.resolve_minutes)  AS resolve_deadline,
           i.first_response_at,
           i.resolved_at,
           i.closed_at,
           (COALESCE(i.first_response_at, i.resolved_at, now())
                > i.created_at + make_interval(mins => p.response_minutes)) AS response_breached,
           (COALESCE(i.resolved_at, now())
                > i.created_at + make_interval(mins => p.resolve_minutes))  AS resolve_breached,
           p.name       AS policy_name,
           a.engineer_id,
           u.full_name  AS engineer,
           (SELECT count(*) FROM alerts al WHERE al.incident_id = i.incident_id) AS alerts_count,
           i.description,
           i.resolution
    FROM incidents i
    JOIN sla_policies p ON p.policy_id = i.policy_id
    LEFT JOIN incident_assignments a ON a.incident_id = i.incident_id AND a.is_current
    LEFT JOIN users u ON u.user_id = a.engineer_id
) b;

-- ---------------------------------------------------------------------
-- Лента алертов
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW v_alerts_feed AS
SELECT a.alert_id,
       a.fired_at,
       s.name         AS source_name,
       s.source_type,
       a.host,
       a.alert_name,
       a.severity,
       a.status,
       a.message,
       a.resolved_at,
       a.incident_id,
       a.received_at
FROM alerts a
JOIN monitoring_sources s ON s.source_id = a.source_id;

-- ---------------------------------------------------------------------
-- История и назначения (с именами вместо идентификаторов)
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW v_incident_history AS
SELECT h.history_id,
       h.incident_id,
       h.event_time,
       h.event_type,
       h.old_status,
       h.new_status,
       h.details,
       COALESCE(u.full_name, 'Система') AS author
FROM incident_history h
LEFT JOIN users u ON u.user_id = h.user_id;

CREATE OR REPLACE VIEW v_assignments AS
SELECT a.assignment_id,
       a.incident_id,
       e.full_name  AS engineer,
       m.full_name  AS assigned_by,
       a.assigned_at,
       a.released_at,
       a.is_current,
       a.comment
FROM incident_assignments a
JOIN users e ON e.user_id = a.engineer_id
JOIN users m ON m.user_id = a.assigned_by;

-- ---------------------------------------------------------------------
-- Нагрузка инженеров
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW v_engineer_load AS
SELECT u.user_id,
       u.full_name,
       u.is_active,
       count(b.incident_id) FILTER (WHERE b.status IN ('assigned', 'in_progress'))  AS open_incidents,
       count(b.incident_id) FILTER (WHERE b.status IN ('resolved', 'closed')
                                      AND b.resolved_at > now() - interval '30 days') AS resolved_30d,
       round((avg(EXTRACT(EPOCH FROM (b.resolved_at - b.created_at)) / 60)
                FILTER (WHERE b.resolved_at > now() - interval '30 days'))::numeric, 1) AS avg_resolve_min,
       count(b.incident_id) FILTER (WHERE b.response_breached OR b.resolve_breached) AS sla_breached
FROM users u
LEFT JOIN v_incident_board b ON b.engineer_id = u.user_id
WHERE u.role = 'engineer'
GROUP BY u.user_id, u.full_name, u.is_active;

-- ---------------------------------------------------------------------
-- Выполнение SLA по действующим политикам (последние 30 суток)
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW v_sla_summary AS
SELECT p.policy_id,
       p.name,
       p.severity,
       p.response_minutes,
       p.resolve_minutes,
       p.description,
       count(b.incident_id)                                                          AS total_incidents,
       count(b.incident_id) FILTER (WHERE NOT (b.response_breached OR b.resolve_breached)) AS in_sla,
       count(b.incident_id) FILTER (WHERE b.response_breached OR b.resolve_breached) AS breached,
       round(100.0 * count(b.incident_id) FILTER (WHERE NOT (b.response_breached OR b.resolve_breached))
             / NULLIF(count(b.incident_id), 0), 1)                                   AS compliance_pct
FROM sla_policies p
LEFT JOIN v_incident_board b ON b.severity = p.severity
                            AND b.created_at > now() - interval '30 days'
WHERE p.is_active
GROUP BY p.policy_id, p.name, p.severity, p.response_minutes, p.resolve_minutes, p.description;

-- ---------------------------------------------------------------------
-- Алерты по часам за сутки (для графика на дашборде)
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW v_alerts_hourly AS
SELECT date_trunc('hour', a.fired_at AT TIME ZONE 'UTC') AT TIME ZONE 'UTC' AS hour,   -- корзины по UTC, не зависят от пояса сессии
       s.source_type,
       count(*)                        AS alerts
FROM alerts a
JOIN monitoring_sources s ON s.source_id = a.source_id
WHERE a.fired_at > now() - interval '24 hours'
GROUP BY 1, 2;

-- ---------------------------------------------------------------------
-- Показатели дашборда (одна строка)
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW v_dashboard_kpi AS
SELECT
    (SELECT count(*) FROM incidents WHERE status IN ('new', 'assigned', 'in_progress'))      AS open_incidents,
    (SELECT count(*) FROM v_incident_board
      WHERE status IN ('new', 'assigned', 'in_progress') AND severity = 'critical')          AS critical_open,
    (SELECT count(*) FROM v_incident_board
      WHERE status IN ('new', 'assigned', 'in_progress') AND sla_state = 'breached')         AS breached_open,
    (SELECT count(*) FROM incidents WHERE status = 'new')                                    AS unassigned,
    (SELECT count(*) FROM alerts WHERE status = 'firing')                                    AS firing_alerts,
    (SELECT count(*) FROM alerts WHERE received_at > now() - interval '1 hour')              AS alerts_last_hour,
    (SELECT count(*) FROM incidents WHERE created_at > now() - interval '24 hours')          AS incidents_24h,
    (SELECT round(100.0 * count(*) FILTER (WHERE NOT (response_breached OR resolve_breached))
                  / NULLIF(count(*), 0), 1)
       FROM v_incident_board
      WHERE status IN ('resolved', 'closed')
        AND created_at > now() - interval '30 days')                                         AS sla_compliance_30d;

-- ---------------------------------------------------------------------
-- Справочные представления (без хэшей паролей)
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW v_users_public AS
SELECT user_id, login, full_name, email, role, is_active, created_at
FROM users;

CREATE OR REPLACE VIEW v_sources AS
SELECT s.source_id,
       s.name,
       s.source_type,
       s.base_url,
       s.poll_interval_sec,
       s.is_enabled,
       s.last_poll_at,
       s.last_poll_status,
       (SELECT count(*) FROM alerts a WHERE a.source_id = s.source_id)                      AS alerts_total,
       (SELECT count(*) FROM alerts a WHERE a.source_id = s.source_id AND a.status = 'firing') AS alerts_firing,
       (SELECT max(a.fired_at) FROM alerts a WHERE a.source_id = s.source_id)               AS last_alert_at
FROM monitoring_sources s;

CREATE OR REPLACE VIEW v_reports AS
SELECT r.report_id,
       r.title,
       r.report_type,
       r.period_start,
       r.period_end,
       u.full_name AS generated_by,
       r.generated_at,
       r.total_incidents,
       r.resolved_incidents,
       r.breached_incidents,
       r.avg_resolve_min,
       r.details
FROM reports r
JOIN users u ON u.user_id = r.generated_by;

CREATE OR REPLACE VIEW v_sla_policies_all AS
SELECT p.policy_id, p.name, p.severity, p.response_minutes, p.resolve_minutes,
       p.description, u.full_name AS approved_by, p.approved_at, p.is_active
FROM sla_policies p
JOIN users u ON u.user_id = p.approved_by;

-- ---------------------------------------------------------------------
-- Страницы «Контроль SLA» и «Отчёты»: выборки, заданные в курсовой работе
-- ---------------------------------------------------------------------
-- Инциденты с нарушенным сроком (реакции или устранения): на сколько минут просрочено и кто отвечает
CREATE OR REPLACE VIEW v_sla_breaches AS
SELECT b.incident_id,
       b.title,
       b.host,
       b.severity,
       b.status,
       b.engineer,
       b.created_at,
       b.response_deadline,
       b.resolve_deadline,
       CASE WHEN b.response_breached THEN
            round(EXTRACT(EPOCH FROM COALESCE(b.first_response_at, b.resolved_at, now()) - b.response_deadline) / 60)::int
       END AS response_overdue_min,
       CASE WHEN b.resolve_breached THEN
            round(EXTRACT(EPOCH FROM COALESCE(b.resolved_at, now()) - b.resolve_deadline) / 60)::int
       END AS resolve_overdue_min
FROM v_incident_board b
WHERE b.response_breached OR b.resolve_breached;

-- Информация об инцидентах по источнику мониторинга: критичность, статус, исполнитель, дата регистрации
CREATE OR REPLACE VIEW v_rep_incidents_by_source AS
SELECT DISTINCT
       s.source_id,
       s.name        AS source_name,
       s.source_type,
       b.incident_id,
       b.title,
       b.host,
       b.severity,
       b.status,
       b.engineer,
       b.created_at
FROM alerts a
JOIN monitoring_sources s ON s.source_id = a.source_id
JOIN v_incident_board b   ON b.incident_id = a.incident_id;

-- Открытые неназначенные инциденты: критичность и сколько минут прошло с регистрации
CREATE OR REPLACE VIEW v_rep_unassigned AS
SELECT b.incident_id,
       b.title,
       b.host,
       b.severity,
       b.status,
       b.created_at,
       round(EXTRACT(EPOCH FROM now() - b.created_at) / 60)::int AS waiting_min,
       b.response_deadline
FROM v_incident_board b
WHERE b.status = 'new' AND b.engineer_id IS NULL;
