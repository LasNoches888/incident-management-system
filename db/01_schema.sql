-- =====================================================================
--  Система управления инцидентами (интеграция Zabbix / Prometheus)
--  01_schema.sql — таблицы, ограничения, индексы (3НФ, 8 таблиц)
--
--  Метод проектирования: восходящий (атрибуты -> сущности -> нормализация).
--  Производные величины (дедлайны SLA, нарушение SLA, severity инцидента)
--  в таблицах НЕ хранятся — они вычисляются в представлениях (3НФ).
-- =====================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ---------------------------------------------------------------------
-- 1. Пользователи системы
-- ---------------------------------------------------------------------
CREATE TABLE users (
    user_id        SERIAL        PRIMARY KEY,
    login          VARCHAR(50)   NOT NULL UNIQUE,
    password_hash  TEXT          NOT NULL,
    full_name      VARCHAR(120)  NOT NULL,
    email          VARCHAR(120)  NOT NULL UNIQUE,
    role           VARCHAR(20)   NOT NULL
                   CHECK (role IN ('head', 'admin', 'engineer', 'observer')),
    is_active      BOOLEAN       NOT NULL DEFAULT TRUE,
    created_at     TIMESTAMPTZ   NOT NULL DEFAULT now()
);
COMMENT ON TABLE  users      IS 'Пользователи: руководитель ИТ (head), администратор (admin), инженер (engineer), наблюдатель (observer)';
COMMENT ON COLUMN users.role IS 'Роль определяет набор доступных операций (см. 04_roles.sql)';

-- ---------------------------------------------------------------------
-- 2. Источники мониторинга
-- ---------------------------------------------------------------------
CREATE TABLE monitoring_sources (
    source_id         SERIAL        PRIMARY KEY,
    name              VARCHAR(100)  NOT NULL UNIQUE,
    source_type       VARCHAR(20)   NOT NULL CHECK (source_type IN ('zabbix', 'prometheus')),
    base_url          VARCHAR(250)  NOT NULL,
    poll_interval_sec INT           NOT NULL DEFAULT 30 CHECK (poll_interval_sec BETWEEN 5 AND 3600),
    is_enabled        BOOLEAN       NOT NULL DEFAULT TRUE,
    last_poll_at      TIMESTAMPTZ,
    last_poll_status  VARCHAR(250),
    created_at        TIMESTAMPTZ   NOT NULL DEFAULT now()
);
COMMENT ON TABLE monitoring_sources IS 'Zabbix / Prometheus, откуда сборщик получает алерты (опрос API или webhook)';

-- ---------------------------------------------------------------------
-- 3. Политики SLA (версионируются: утверждённая версия не меняется)
-- ---------------------------------------------------------------------
CREATE TABLE sla_policies (
    policy_id         SERIAL        PRIMARY KEY,
    name              VARCHAR(100)  NOT NULL,
    severity          VARCHAR(10)   NOT NULL CHECK (severity IN ('low', 'medium', 'high', 'critical')),
    response_minutes  INT           NOT NULL CHECK (response_minutes > 0),
    resolve_minutes   INT           NOT NULL CHECK (resolve_minutes >= response_minutes),
    description       TEXT,
    approved_by       INT           NOT NULL REFERENCES users (user_id),
    approved_at       TIMESTAMPTZ   NOT NULL DEFAULT now(),
    is_active         BOOLEAN       NOT NULL DEFAULT TRUE
);
-- на каждый уровень критичности действует ровно одна активная политика
CREATE UNIQUE INDEX ux_sla_active_per_severity ON sla_policies (severity) WHERE is_active;

-- ---------------------------------------------------------------------
-- 4. Инциденты
--    severity и дедлайны не хранятся: severity берётся из sla_policies,
--    дедлайны = created_at + response/resolve_minutes политики.
-- ---------------------------------------------------------------------
CREATE TABLE incidents (
    incident_id      SERIAL        PRIMARY KEY,
    title            VARCHAR(300)  NOT NULL,
    description      TEXT,
    host             VARCHAR(120)  NOT NULL,
    status           VARCHAR(15)   NOT NULL DEFAULT 'new'
                     CHECK (status IN ('new', 'assigned', 'in_progress', 'resolved', 'closed')),
    policy_id        INT           NOT NULL REFERENCES sla_policies (policy_id),
    created_by       INT           REFERENCES users (user_id),         -- NULL = создан автоматически из алерта
    created_at       TIMESTAMPTZ   NOT NULL DEFAULT now(),
    first_response_at TIMESTAMPTZ,                                     -- взят в работу
    resolved_at      TIMESTAMPTZ,
    closed_at        TIMESTAMPTZ,
    resolution       TEXT
);
CREATE INDEX ix_incidents_status  ON incidents (status);
CREATE INDEX ix_incidents_created ON incidents (created_at DESC);
CREATE INDEX ix_incidents_host    ON incidents (host);

-- ---------------------------------------------------------------------
-- 5. Алерты, пришедшие из систем мониторинга
-- ---------------------------------------------------------------------
CREATE TABLE alerts (
    alert_id     BIGSERIAL     PRIMARY KEY,
    source_id    INT           NOT NULL REFERENCES monitoring_sources (source_id),
    external_id  VARCHAR(200)  NOT NULL,           -- eventid (Zabbix) / отпечаток меток (Prometheus)
    host         VARCHAR(120)  NOT NULL,
    alert_name   VARCHAR(250)  NOT NULL,
    severity     VARCHAR(10)   NOT NULL CHECK (severity IN ('low', 'medium', 'high', 'critical')),
    status       VARCHAR(10)   NOT NULL DEFAULT 'firing' CHECK (status IN ('firing', 'resolved')),
    message      TEXT,
    labels       JSONB         NOT NULL DEFAULT '{}'::jsonb,
    fired_at     TIMESTAMPTZ   NOT NULL,
    resolved_at  TIMESTAMPTZ,
    received_at  TIMESTAMPTZ   NOT NULL DEFAULT now(),
    incident_id  INT           REFERENCES incidents (incident_id),
    CONSTRAINT uq_alert_event UNIQUE (source_id, external_id, fired_at)
);
CREATE INDEX ix_alerts_status   ON alerts (status);
CREATE INDEX ix_alerts_fired    ON alerts (fired_at DESC);
CREATE INDEX ix_alerts_incident ON alerts (incident_id);
CREATE INDEX ix_alerts_host     ON alerts (host, alert_name);

-- ---------------------------------------------------------------------
-- 6. Назначения исполнителей
-- ---------------------------------------------------------------------
CREATE TABLE incident_assignments (
    assignment_id  SERIAL       PRIMARY KEY,
    incident_id    INT          NOT NULL REFERENCES incidents (incident_id),
    engineer_id    INT          NOT NULL REFERENCES users (user_id),
    assigned_by    INT          NOT NULL REFERENCES users (user_id),
    assigned_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    released_at    TIMESTAMPTZ,
    is_current     BOOLEAN      NOT NULL DEFAULT TRUE,
    comment        TEXT
);
-- у инцидента не более одного текущего исполнителя
CREATE UNIQUE INDEX ux_assignment_current ON incident_assignments (incident_id) WHERE is_current;
CREATE INDEX ix_assignment_engineer ON incident_assignments (engineer_id);

-- ---------------------------------------------------------------------
-- 7. История инцидента (журнал аудита, запись неизменяема)
-- ---------------------------------------------------------------------
CREATE TABLE incident_history (
    history_id   BIGSERIAL    PRIMARY KEY,
    incident_id  INT          NOT NULL REFERENCES incidents (incident_id),
    user_id      INT          REFERENCES users (user_id),              -- NULL = система
    event_time   TIMESTAMPTZ  NOT NULL DEFAULT now(),
    event_type   VARCHAR(20)  NOT NULL
                 CHECK (event_type IN ('created', 'alert_attached', 'assigned', 'status_changed',
                                       'comment', 'escalated', 'auto_resolved', 'sla_breach')),
    old_status   VARCHAR(15),
    new_status   VARCHAR(15),
    details      TEXT
);
CREATE INDEX ix_history_incident ON incident_history (incident_id, event_time);

-- ---------------------------------------------------------------------
-- 8. Отчёты (снимок агрегатов за период)
-- ---------------------------------------------------------------------
CREATE TABLE reports (
    report_id          SERIAL        PRIMARY KEY,
    title              VARCHAR(200)  NOT NULL,
    report_type        VARCHAR(10)   NOT NULL CHECK (report_type IN ('daily', 'weekly', 'monthly', 'custom')),
    period_start       TIMESTAMPTZ   NOT NULL,
    period_end         TIMESTAMPTZ   NOT NULL CHECK (period_end > period_start),
    generated_by       INT           NOT NULL REFERENCES users (user_id),
    generated_at       TIMESTAMPTZ   NOT NULL DEFAULT now(),
    total_incidents    INT           NOT NULL,
    resolved_incidents INT           NOT NULL,
    breached_incidents INT           NOT NULL,
    avg_resolve_min    NUMERIC(10,1),
    details            JSONB         NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX ix_reports_period ON reports (period_start DESC);
