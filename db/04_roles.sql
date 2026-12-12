-- =====================================================================
--  04_roles.sql — роли PostgreSQL и разграничение прав
--
--  Модель доступа:
--   * incident_app       — учётная запись, под которой подключается клиентское приложение.
--                          Сама по себе прав не имеет (NOINHERIT), может лишь пройти
--                          аутентификацию и переключиться (SET ROLE) в роль вошедшего пользователя.
--   * app_observer      — только просмотр (дашборд, инциденты, алерты)
--   * app_engineer      — наблюдатель + смена статуса и комментарии своих инцидентов
--   * app_admin         — инженер + регистрация инцидентов, назначение исполнителей, ведение пользователей
--                          и источников, формирование отчётов (как в разделе 3.2 курсовой работы)
--   * app_head          — администратор + утверждение SLA, чтение таблиц и SQL-консоль
--   * incident_collector — сборщик алертов: только функции приёма алертов
--
--  Пароли ниже — учебные. В боевой среде заменить:  ALTER ROLE ... PASSWORD '...';
-- =====================================================================

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_observer') THEN CREATE ROLE app_observer NOLOGIN; END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_engineer') THEN CREATE ROLE app_engineer NOLOGIN; END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_admin')    THEN CREATE ROLE app_admin    NOLOGIN; END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_head')     THEN CREATE ROLE app_head     NOLOGIN; END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'incident_app') THEN
        CREATE ROLE incident_app LOGIN NOINHERIT PASSWORD 'incident_app_pwd';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'incident_collector') THEN
        CREATE ROLE incident_collector LOGIN PASSWORD 'incident_collector_pwd';
    END IF;
END $$;

-- иерархия: каждая роль включает права предыдущей
GRANT app_observer TO app_engineer;
GRANT app_engineer TO app_admin;
GRANT app_admin    TO app_head;
-- служебная учётная запись приложения может переключаться в любую из ролей
GRANT app_observer, app_engineer, app_admin, app_head TO incident_app;

GRANT USAGE ON SCHEMA public TO app_observer, app_engineer, app_admin, app_head, incident_app, incident_collector;

-- закрыть всё лишнее: прямого доступа к таблицам у прикладных ролей нет
REVOKE ALL ON ALL TABLES    IN SCHEMA public FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC;

-- ---------------------------------------------------------------------
-- incident_app: только вход
-- ---------------------------------------------------------------------
GRANT EXECUTE ON FUNCTION fn_authenticate(text, text) TO incident_app;

-- ---------------------------------------------------------------------
-- Наблюдатель: чтение через представления
-- ---------------------------------------------------------------------
GRANT SELECT ON v_dashboard_kpi, v_incident_board, v_alerts_feed, v_alerts_hourly,
                v_sla_summary, v_sla_breaches, v_incident_history, v_assignments TO app_observer;

-- ---------------------------------------------------------------------
-- Инженер: + смена статуса и комментарии
-- ---------------------------------------------------------------------
GRANT EXECUTE ON FUNCTION sp_change_status(int, text, int, text) TO app_engineer;
GRANT EXECUTE ON FUNCTION sp_add_comment(int, int, text)         TO app_engineer;

-- ---------------------------------------------------------------------
-- Администратор: + регистрация, назначение, ведение пользователей и источников, отчёты
-- ---------------------------------------------------------------------
GRANT SELECT  ON v_engineer_load, v_sources, v_users_public, v_reports, v_sla_policies_all,
                 v_rep_incidents_by_source, v_rep_unassigned TO app_admin;
GRANT EXECUTE ON FUNCTION sp_register_incident(int, text, text, text, text) TO app_admin;
GRANT EXECUTE ON FUNCTION sp_assign_incident(int, int, int, text)           TO app_admin;
GRANT EXECUTE ON FUNCTION sp_generate_report(int, text, timestamptz, timestamptz, text) TO app_admin;
GRANT EXECUTE ON FUNCTION sp_create_user(int, text, text, text, text, text) TO app_admin;
GRANT EXECUTE ON FUNCTION sp_set_user_active(int, int, boolean)             TO app_admin;
GRANT EXECUTE ON FUNCTION sp_set_source_enabled(int, int, boolean)          TO app_admin;

-- ---------------------------------------------------------------------
-- Руководитель: + утверждение нормативов SLA; чтение таблиц (кроме хэшей паролей)
-- ---------------------------------------------------------------------
GRANT EXECUTE ON FUNCTION sp_approve_sla(int, text, int, int, text, text)                TO app_head;

GRANT SELECT ON monitoring_sources, sla_policies, alerts, incidents,
                incident_assignments, incident_history, reports TO app_head;
GRANT SELECT (user_id, login, full_name, email, role, is_active, created_at) ON users TO app_head;

-- ---------------------------------------------------------------------
-- Сборщик алертов
-- ---------------------------------------------------------------------
GRANT SELECT  ON monitoring_sources TO incident_collector;
GRANT EXECUTE ON FUNCTION ingest_alert(int, text, text, text, text, text, text, jsonb, timestamptz, timestamptz),
                          sp_resolve_alert(int, text, timestamptz),
                          sp_resolve_missing(int, text[]),
                          fn_firing_external_ids(int),
                          sp_touch_source(int, text),
                          sp_check_sla()
      TO incident_collector;
