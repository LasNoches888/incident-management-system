-- =====================================================================
--  03_functions.sql — хранимые процедуры (PL/pgSQL) и триггеры
--
--  Принцип: приложение и сборщик не пишут в таблицы напрямую, а вызывают
--  SECURITY DEFINER-функции. Функции проверяют роль пользователя, поэтому
--  права разграничены и на уровне приложения, и на уровне СУБД.
-- =====================================================================

-- функции, создаваемые ниже, по умолчанию недоступны PUBLIC (права выдаются в 04_roles.sql)
ALTER DEFAULT PRIVILEGES REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;

-- ---------------------------------------------------------------------
-- Вспомогательные функции
-- ---------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_severity_rank(p_sev text) RETURNS int
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE p_sev WHEN 'low' THEN 1 WHEN 'medium' THEN 2 WHEN 'high' THEN 3 WHEN 'critical' THEN 4 ELSE 0 END
$$;

CREATE OR REPLACE FUNCTION fn_policy_for(p_severity text) RETURNS int
LANGUAGE sql STABLE AS $$
    SELECT policy_id FROM sla_policies WHERE severity = p_severity AND is_active
$$;

CREATE OR REPLACE FUNCTION fn_user_role(p_user_id int) RETURNS text
LANGUAGE sql STABLE AS $$
    SELECT role::text FROM users WHERE user_id = p_user_id AND is_active
$$;

-- проверка, что пользователь существует, активен и имеет одну из ролей
CREATE OR REPLACE FUNCTION fn_require_role(p_user_id int, p_roles text[]) RETURNS void
LANGUAGE plpgsql STABLE AS $$
DECLARE
    v_role text := fn_user_role(p_user_id);
BEGIN
    IF v_role IS NULL THEN
        RAISE EXCEPTION 'Пользователь % не найден или заблокирован', p_user_id USING ERRCODE = '28000';
    END IF;
    IF NOT (v_role = ANY (p_roles)) THEN
        RAISE EXCEPTION 'Недостаточно прав: роль "%" не может выполнить эту операцию', v_role USING ERRCODE = '42501';
    END IF;
END $$;

-- запись в журнал истории
CREATE OR REPLACE FUNCTION fn_log(p_incident int, p_user int, p_type text,
                                  p_old text, p_new text, p_details text) RETURNS void
LANGUAGE sql AS $$
    INSERT INTO incident_history (incident_id, user_id, event_type, old_status, new_status, details)
    VALUES (p_incident, p_user, p_type, p_old, p_new, p_details)
$$;

-- ---------------------------------------------------------------------
-- Аутентификация (пароли хранятся как bcrypt-хэш, pgcrypto)
-- ---------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_authenticate(p_login text, p_password text)
RETURNS TABLE (user_id int, full_name text, role text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT u.user_id, u.full_name::text, u.role::text
    FROM users u
    WHERE u.login = p_login
      AND u.is_active
      AND u.password_hash = crypt(p_password, u.password_hash)
$$;

-- =====================================================================
--  ТРИГГЕРЫ
-- =====================================================================

-- ---------------------------------------------------------------------
-- T1. Новый алерт -> создать инцидент или присоединить к открытому
--     (дедупликация по хосту и названию алерта, эскалация критичности)
-- ---------------------------------------------------------------------
CREATE OR REPLACE FUNCTION trg_alert_bi() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v_inc     int;
    v_cur_sev text;
    v_pol     int;
BEGIN
    IF NEW.incident_id IS NOT NULL THEN
        RETURN NEW;                                   -- уже привязан (ручная загрузка)
    END IF;

    SELECT i.incident_id, p.severity
      INTO v_inc, v_cur_sev
      FROM incidents i
      JOIN sla_policies p ON p.policy_id = i.policy_id
     WHERE i.status IN ('new', 'assigned', 'in_progress')
       AND i.host = NEW.host
       AND EXISTS (SELECT 1 FROM alerts a
                    WHERE a.incident_id = i.incident_id AND a.alert_name = NEW.alert_name)
     ORDER BY i.created_at DESC
     LIMIT 1;

    IF v_inc IS NULL THEN
        IF NEW.status = 'resolved' THEN
            RETURN NEW;                               -- уже восстановленный алерт инцидент не создаёт
        END IF;
        v_pol := fn_policy_for(NEW.severity);
        IF v_pol IS NULL THEN
            RAISE EXCEPTION 'Нет активной SLA-политики для критичности "%"', NEW.severity;
        END IF;
        INSERT INTO incidents (title, description, host, policy_id, created_at)
        VALUES (NEW.alert_name || ' на ' || NEW.host,
                COALESCE(NEW.message, NEW.alert_name),
                NEW.host, v_pol, LEAST(NEW.fired_at, now()))
        RETURNING incident_id INTO v_inc;
        PERFORM fn_log(v_inc, NULL, 'created', NULL, 'new',
                       format('Автоматически создан из алерта источника #%s (%s)', NEW.source_id, NEW.external_id));
    ELSE
        PERFORM fn_log(v_inc, NULL, 'alert_attached', NULL, NULL,
                       format('Повторный алерт источника #%s (%s), критичность %s', NEW.source_id, NEW.external_id, NEW.severity));
        IF fn_severity_rank(NEW.severity) > fn_severity_rank(v_cur_sev) THEN
            UPDATE incidents SET policy_id = fn_policy_for(NEW.severity) WHERE incident_id = v_inc;
            PERFORM fn_log(v_inc, NULL, 'escalated', NULL, NULL,
                           format('Критичность повышена: %s -> %s', v_cur_sev, NEW.severity));
        END IF;
    END IF;

    NEW.incident_id := v_inc;
    RETURN NEW;
END $$;

CREATE TRIGGER trg_alert_before_insert
    BEFORE INSERT ON alerts
    FOR EACH ROW EXECUTE FUNCTION trg_alert_bi();

-- ---------------------------------------------------------------------
-- T2. Алерт восстановился -> автозакрытие / уведомление в истории
-- ---------------------------------------------------------------------
CREATE OR REPLACE FUNCTION trg_alert_au() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v_status text;
    v_firing int;
BEGIN
    IF OLD.status = 'firing' AND NEW.status = 'resolved' AND NEW.incident_id IS NOT NULL THEN
        SELECT status INTO v_status FROM incidents WHERE incident_id = NEW.incident_id;
        SELECT count(*) INTO v_firing FROM alerts
         WHERE incident_id = NEW.incident_id AND status = 'firing';

        IF v_firing = 0 THEN
            IF v_status IN ('new', 'assigned') THEN
                PERFORM set_config('app.user_id', '', true);
                PERFORM set_config('app.comment',
                                   'Источник мониторинга сообщил о восстановлении, работы не начинались', true);
                PERFORM set_config('app.auto', '1', true);
                UPDATE incidents
                   SET status = 'resolved',
                       resolution = 'Устранено автоматически: проблема исчезла на стороне мониторинга'
                 WHERE incident_id = NEW.incident_id;
                PERFORM set_config('app.auto', '', true);
            ELSIF v_status = 'in_progress' THEN
                PERFORM fn_log(NEW.incident_id, NULL, 'comment', NULL, NULL,
                               'Источник мониторинга сообщил о восстановлении. Требуется подтверждение инженера.');
            END IF;
        END IF;
    END IF;
    RETURN NULL;
END $$;

CREATE TRIGGER trg_alert_after_update
    AFTER UPDATE ON alerts
    FOR EACH ROW EXECUTE FUNCTION trg_alert_au();

-- ---------------------------------------------------------------------
-- T3. Смена статуса инцидента -> служебные метки времени
-- ---------------------------------------------------------------------
CREATE OR REPLACE FUNCTION trg_incident_bu() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status IS DISTINCT FROM OLD.status THEN
        IF NEW.status = 'in_progress' AND NEW.first_response_at IS NULL THEN
            NEW.first_response_at := now();
        END IF;
        IF NEW.status = 'resolved' THEN
            NEW.resolved_at := now();
        END IF;
        IF NEW.status = 'closed' THEN
            NEW.closed_at := now();
            NEW.resolved_at := COALESCE(NEW.resolved_at, now());
        END IF;
        IF OLD.status IN ('resolved', 'closed') AND NEW.status IN ('in_progress', 'assigned') THEN
            NEW.resolved_at := NULL;                  -- повторное открытие
            NEW.closed_at   := NULL;
        END IF;
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER trg_incident_before_update
    BEFORE UPDATE ON incidents
    FOR EACH ROW EXECUTE FUNCTION trg_incident_bu();

-- ---------------------------------------------------------------------
-- T4. Смена статуса -> запись в журнал (автор берётся из app.user_id)
-- ---------------------------------------------------------------------
CREATE OR REPLACE FUNCTION trg_incident_au() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status IS DISTINCT FROM OLD.status THEN
        PERFORM fn_log(NEW.incident_id,
                       NULLIF(current_setting('app.user_id', true), '')::int,
                       CASE WHEN current_setting('app.auto', true) = '1' THEN 'auto_resolved' ELSE 'status_changed' END,
                       OLD.status, NEW.status,
                       NULLIF(current_setting('app.comment', true), ''));
    END IF;
    RETURN NULL;
END $$;

CREATE TRIGGER trg_incident_after_update
    AFTER UPDATE ON incidents
    FOR EACH ROW EXECUTE FUNCTION trg_incident_au();

-- ---------------------------------------------------------------------
-- T5. Назначение исполнителя: проверка роли, снятие прежнего назначения
-- ---------------------------------------------------------------------
CREATE OR REPLACE FUNCTION trg_assignment_bi() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v_role   text;
    v_active boolean;
    v_status text;
BEGIN
    SELECT role, is_active INTO v_role, v_active FROM users WHERE user_id = NEW.engineer_id;
    IF v_role IS DISTINCT FROM 'engineer' OR NOT v_active THEN
        RAISE EXCEPTION 'Исполнителем может быть только активный инженер поддержки';
    END IF;

    SELECT status INTO v_status FROM incidents WHERE incident_id = NEW.incident_id;
    IF v_status IS NULL THEN
        RAISE EXCEPTION 'Инцидент % не найден', NEW.incident_id;
    END IF;
    IF v_status IN ('resolved', 'closed') THEN
        RAISE EXCEPTION 'Нельзя назначить исполнителя на инцидент в статусе "%"', v_status;
    END IF;

    UPDATE incident_assignments
       SET is_current = FALSE, released_at = now()
     WHERE incident_id = NEW.incident_id AND is_current;
    RETURN NEW;
END $$;

CREATE TRIGGER trg_assignment_before_insert
    BEFORE INSERT ON incident_assignments
    FOR EACH ROW EXECUTE FUNCTION trg_assignment_bi();

CREATE OR REPLACE FUNCTION trg_assignment_ai() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v_name text;
BEGIN
    SELECT full_name INTO v_name FROM users WHERE user_id = NEW.engineer_id;
    PERFORM fn_log(NEW.incident_id, NEW.assigned_by, 'assigned', NULL, NULL,
                   'Назначен исполнитель: ' || v_name || COALESCE('. ' || NULLIF(NEW.comment, ''), ''));
    -- новый или возвращённый в очередь инцидент переходит в «назначен»
    UPDATE incidents SET status = 'assigned'
     WHERE incident_id = NEW.incident_id AND status IN ('new', 'in_progress');
    RETURN NULL;
END $$;

CREATE TRIGGER trg_assignment_after_insert
    AFTER INSERT ON incident_assignments
    FOR EACH ROW EXECUTE FUNCTION trg_assignment_ai();

-- ---------------------------------------------------------------------
-- T6. Журнал истории неизменяем (аудит)
-- ---------------------------------------------------------------------
CREATE OR REPLACE FUNCTION trg_history_immutable() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Журнал истории инцидентов неизменяем (операция % запрещена)', TG_OP
        USING ERRCODE = '42501';
END $$;

CREATE TRIGGER trg_history_no_change
    BEFORE UPDATE OR DELETE ON incident_history
    FOR EACH ROW EXECUTE FUNCTION trg_history_immutable();

-- =====================================================================
--  ПРОЦЕДУРЫ ДЛЯ СБОРЩИКА АЛЕРТОВ
-- =====================================================================

-- Приём одного алерта: идемпотентно (повторная отправка не создаёт дублей)
CREATE OR REPLACE FUNCTION ingest_alert(
    p_source_id   int,
    p_external_id text,
    p_host        text,
    p_name        text,
    p_severity    text,
    p_status      text,
    p_message     text,
    p_labels      jsonb,
    p_fired_at    timestamptz,
    p_resolved_at timestamptz DEFAULT NULL
) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    v_id  bigint;
    v_old text;
BEGIN
    SELECT alert_id, status INTO v_id, v_old
      FROM alerts
     WHERE source_id = p_source_id AND external_id = p_external_id AND fired_at = p_fired_at;

    IF FOUND THEN
        IF p_status = 'resolved' AND v_old = 'firing' THEN
            UPDATE alerts SET status = 'resolved', resolved_at = COALESCE(p_resolved_at, now())
             WHERE alert_id = v_id;
        END IF;
        RETURN v_id;
    END IF;

    INSERT INTO alerts (source_id, external_id, host, alert_name, severity, status,
                        message, labels, fired_at, resolved_at)
    VALUES (p_source_id, p_external_id, p_host, p_name, p_severity, p_status,
            p_message, COALESCE(p_labels, '{}'::jsonb), p_fired_at,
            CASE WHEN p_status = 'resolved' THEN COALESCE(p_resolved_at, now()) END)
    RETURNING alert_id INTO v_id;
    RETURN v_id;
END $$;

-- Пометить восстановленным конкретный алерт (webhook / Zabbix)
CREATE OR REPLACE FUNCTION sp_resolve_alert(p_source_id int, p_external_id text, p_resolved_at timestamptz DEFAULT NULL)
RETURNS int
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    r record;
    n int := 0;
BEGIN
    FOR r IN SELECT alert_id FROM alerts
              WHERE source_id = p_source_id AND external_id = p_external_id AND status = 'firing'
    LOOP
        UPDATE alerts SET status = 'resolved', resolved_at = COALESCE(p_resolved_at, now())
         WHERE alert_id = r.alert_id;
        n := n + 1;
    END LOOP;
    RETURN n;
END $$;

-- Пометить восстановленными все активные алерты источника, которых нет в списке p_active_ids
-- (опрос Prometheus: исчезнувший из /api/v1/alerts алерт = восстановлен)
CREATE OR REPLACE FUNCTION sp_resolve_missing(p_source_id int, p_active_ids text[])
RETURNS int
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    r record;
    n int := 0;
BEGIN
    FOR r IN SELECT alert_id FROM alerts
              WHERE source_id = p_source_id AND status = 'firing'
                AND NOT (external_id = ANY (COALESCE(p_active_ids, ARRAY[]::text[])))
    LOOP
        UPDATE alerts SET status = 'resolved', resolved_at = now() WHERE alert_id = r.alert_id;
        n := n + 1;
    END LOOP;
    RETURN n;
END $$;

CREATE OR REPLACE FUNCTION fn_firing_external_ids(p_source_id int)
RETURNS TABLE (external_id text, fired_at timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT a.external_id::text, a.fired_at FROM alerts a
     WHERE a.source_id = p_source_id AND a.status = 'firing'
$$;

CREATE OR REPLACE FUNCTION sp_touch_source(p_source_id int, p_status text) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    UPDATE monitoring_sources
       SET last_poll_at = now(), last_poll_status = left(p_status, 250)
     WHERE source_id = p_source_id
$$;

-- Контроль SLA: один раз фиксирует в истории факт нарушения срока
CREATE OR REPLACE FUNCTION sp_check_sla() RETURNS int
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    r record;
    n int := 0;
BEGIN
    FOR r IN
        SELECT i.incident_id, 'Нарушен срок реакции по SLA' AS msg
          FROM incidents i JOIN sla_policies p ON p.policy_id = i.policy_id
         WHERE i.status IN ('new', 'assigned')
           AND now() > i.created_at + make_interval(mins => p.response_minutes)
           AND NOT EXISTS (SELECT 1 FROM incident_history h
                            WHERE h.incident_id = i.incident_id AND h.event_type = 'sla_breach'
                              AND h.details = 'Нарушен срок реакции по SLA')
        UNION ALL
        SELECT i.incident_id, 'Нарушен срок устранения по SLA'
          FROM incidents i JOIN sla_policies p ON p.policy_id = i.policy_id
         WHERE i.status IN ('new', 'assigned', 'in_progress')
           AND now() > i.created_at + make_interval(mins => p.resolve_minutes)
           AND NOT EXISTS (SELECT 1 FROM incident_history h
                            WHERE h.incident_id = i.incident_id AND h.event_type = 'sla_breach'
                              AND h.details = 'Нарушен срок устранения по SLA')
    LOOP
        PERFORM fn_log(r.incident_id, NULL, 'sla_breach', NULL, NULL, r.msg);
        n := n + 1;
    END LOOP;
    RETURN n;
END $$;

-- =====================================================================
--  ПРОЦЕДУРЫ ДЛЯ ПРИЛОЖЕНИЯ (все получают p_user_id и проверяют роль)
-- =====================================================================

-- Администратор / руководитель: ручная регистрация инцидента
CREATE OR REPLACE FUNCTION sp_register_incident(p_user_id int, p_title text, p_description text,
                                                p_host text, p_severity text) RETURNS int
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    v_pol int;
    v_id  int;
BEGIN
    PERFORM fn_require_role(p_user_id, ARRAY['head', 'admin']);
    IF COALESCE(trim(p_title), '') = '' THEN RAISE EXCEPTION 'Заголовок инцидента не может быть пустым'; END IF;
    IF COALESCE(trim(p_host), '') = ''  THEN RAISE EXCEPTION 'Укажите хост или систему'; END IF;
    v_pol := fn_policy_for(p_severity);
    IF v_pol IS NULL THEN
        RAISE EXCEPTION 'Нет активной SLA-политики для критичности "%"', p_severity;
    END IF;
    INSERT INTO incidents (title, description, host, policy_id, created_by)
    VALUES (trim(p_title), NULLIF(trim(p_description), ''), trim(p_host), v_pol, p_user_id)
    RETURNING incident_id INTO v_id;
    PERFORM fn_log(v_id, p_user_id, 'created', NULL, 'new', 'Зарегистрирован вручную');
    RETURN v_id;
END $$;

-- Администратор / руководитель: назначение (или переназначение) исполнителя
CREATE OR REPLACE FUNCTION sp_assign_incident(p_incident_id int, p_engineer_id int,
                                              p_user_id int, p_comment text DEFAULT NULL) RETURNS int
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    v_id int;
BEGIN
    PERFORM fn_require_role(p_user_id, ARRAY['head', 'admin']);
    PERFORM set_config('app.user_id', p_user_id::text, true);
    PERFORM set_config('app.comment', COALESCE(p_comment, ''), true);
    INSERT INTO incident_assignments (incident_id, engineer_id, assigned_by, comment)
    VALUES (p_incident_id, p_engineer_id, p_user_id, NULLIF(trim(p_comment), ''))
    RETURNING assignment_id INTO v_id;
    RETURN v_id;
END $$;

-- Смена статуса с контролем допустимых переходов и прав
CREATE OR REPLACE FUNCTION sp_change_status(p_incident_id int, p_new_status text,
                                            p_user_id int, p_comment text DEFAULT NULL) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    v_role text;
    v_old  text;
    v_eng  int;
BEGIN
    PERFORM fn_require_role(p_user_id, ARRAY['head', 'admin', 'engineer']);
    v_role := fn_user_role(p_user_id);

    SELECT status INTO v_old FROM incidents WHERE incident_id = p_incident_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Инцидент % не найден', p_incident_id;
    END IF;

    IF NOT (   (v_old = 'assigned'    AND p_new_status = 'in_progress')
            OR (v_old = 'in_progress' AND p_new_status IN ('resolved', 'assigned'))
            OR (v_old = 'resolved'    AND p_new_status IN ('closed', 'in_progress'))
            OR (v_old IN ('new', 'assigned', 'in_progress') AND p_new_status = 'closed'
                AND v_role IN ('admin', 'head'))) THEN
        RAISE EXCEPTION 'Переход статуса "%" -> "%" недопустим', v_old, p_new_status;
    END IF;

    IF v_role = 'engineer' THEN
        SELECT engineer_id INTO v_eng FROM incident_assignments
         WHERE incident_id = p_incident_id AND is_current;
        IF v_eng IS DISTINCT FROM p_user_id THEN
            RAISE EXCEPTION 'Инженер может менять статус только назначенных ему инцидентов';
        END IF;
        IF p_new_status = 'closed' THEN
            RAISE EXCEPTION 'Закрывать инциденты может только администратор или руководитель';
        END IF;
    END IF;

    IF p_new_status = 'resolved' AND COALESCE(trim(p_comment), '') = '' THEN
        RAISE EXCEPTION 'Опишите, как был устранён инцидент';
    END IF;

    PERFORM set_config('app.user_id', p_user_id::text, true);
    PERFORM set_config('app.comment', COALESCE(p_comment, ''), true);
    UPDATE incidents
       SET status = p_new_status,
           resolution = CASE WHEN p_new_status = 'resolved' THEN trim(p_comment) ELSE resolution END
     WHERE incident_id = p_incident_id;
END $$;

-- Комментарий к инциденту (инженер — только к своим)
CREATE OR REPLACE FUNCTION sp_add_comment(p_incident_id int, p_user_id int, p_text text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    v_role text;
    v_eng  int;
BEGIN
    PERFORM fn_require_role(p_user_id, ARRAY['head', 'admin', 'engineer']);
    v_role := fn_user_role(p_user_id);
    IF NOT EXISTS (SELECT 1 FROM incidents WHERE incident_id = p_incident_id) THEN
        RAISE EXCEPTION 'Инцидент % не найден', p_incident_id;
    END IF;
    IF COALESCE(trim(p_text), '') = '' THEN
        RAISE EXCEPTION 'Комментарий не может быть пустым';
    END IF;
    IF v_role = 'engineer' THEN
        SELECT engineer_id INTO v_eng FROM incident_assignments
         WHERE incident_id = p_incident_id AND is_current;
        IF v_eng IS DISTINCT FROM p_user_id THEN
            RAISE EXCEPTION 'Инженер может комментировать только назначенные ему инциденты';
        END IF;
    END IF;
    PERFORM fn_log(p_incident_id, p_user_id, 'comment', NULL, NULL, trim(p_text));
END $$;

-- Руководитель и администратор: формирование отчёта за период
CREATE OR REPLACE FUNCTION sp_generate_report(p_user_id int, p_type text, p_from timestamptz,
                                              p_to timestamptz, p_title text DEFAULT NULL) RETURNS int
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    v_total    int;
    v_resolved int;
    v_breached int;
    v_avg      numeric;
    v_details  jsonb;
    v_id       int;
BEGIN
    PERFORM fn_require_role(p_user_id, ARRAY['head', 'admin']);
    IF p_to <= p_from THEN
        RAISE EXCEPTION 'Конец периода должен быть позже его начала';
    END IF;

    SELECT count(*),
           count(*) FILTER (WHERE status IN ('resolved', 'closed')),
           count(*) FILTER (WHERE response_breached OR resolve_breached),
           round((avg(EXTRACT(EPOCH FROM (resolved_at - created_at)) / 60)
                    FILTER (WHERE resolved_at IS NOT NULL))::numeric, 1)
      INTO v_total, v_resolved, v_breached, v_avg
      FROM v_incident_board
     WHERE created_at >= p_from AND created_at < p_to;

    v_details := jsonb_build_object(
        'alerts_total', (SELECT count(*) FROM alerts WHERE fired_at >= p_from AND fired_at < p_to),
        'by_severity', COALESCE((SELECT jsonb_object_agg(severity, c)
                                   FROM (SELECT severity, count(*) AS c FROM v_incident_board
                                          WHERE created_at >= p_from AND created_at < p_to
                                          GROUP BY severity) s), '{}'::jsonb),
        'top_hosts', COALESCE((SELECT jsonb_agg(jsonb_build_object('host', host, 'incidents', c))
                                 FROM (SELECT host, count(*) AS c FROM v_incident_board
                                        WHERE created_at >= p_from AND created_at < p_to
                                        GROUP BY host ORDER BY c DESC, host LIMIT 5) t), '[]'::jsonb));

    INSERT INTO reports (title, report_type, period_start, period_end, generated_by,
                         total_incidents, resolved_incidents, breached_incidents, avg_resolve_min, details)
    VALUES (COALESCE(NULLIF(trim(p_title), ''),
                     format('Отчёт по инцидентам (%s): %s — %s', p_type,
                            to_char(p_from, 'DD.MM.YYYY'), to_char(p_to, 'DD.MM.YYYY'))),
            p_type, p_from, p_to, p_user_id, v_total, v_resolved, v_breached, v_avg, v_details)
    RETURNING report_id INTO v_id;
    RETURN v_id;
END $$;

-- Руководитель: утверждение новой версии SLA (прежняя версия деактивируется, но остаётся в базе)
CREATE OR REPLACE FUNCTION sp_approve_sla(p_user_id int, p_severity text, p_response_min int,
                                          p_resolve_min int, p_name text, p_description text) RETURNS int
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    v_id int;
BEGIN
    PERFORM fn_require_role(p_user_id, ARRAY['head']);
    IF p_resolve_min < p_response_min THEN
        RAISE EXCEPTION 'Срок устранения не может быть меньше срока реакции';
    END IF;
    UPDATE sla_policies SET is_active = FALSE WHERE severity = p_severity AND is_active;
    INSERT INTO sla_policies (name, severity, response_minutes, resolve_minutes, description, approved_by)
    VALUES (COALESCE(NULLIF(trim(p_name), ''), 'SLA: ' || p_severity), p_severity,
            p_response_min, p_resolve_min, NULLIF(trim(p_description), ''), p_user_id)
    RETURNING policy_id INTO v_id;
    RETURN v_id;
END $$;

-- Руководитель и администратор: ведение справочников пользователей и источников мониторинга.
-- Администратор не может создавать и блокировать учётные записи руководителя и других администраторов.
CREATE OR REPLACE FUNCTION sp_create_user(p_actor int, p_login text, p_password text, p_full_name text,
                                          p_email text, p_role text) RETURNS int
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    v_id int;
BEGIN
    PERFORM fn_require_role(p_actor, ARRAY['head', 'admin']);
    IF fn_user_role(p_actor) = 'admin' AND p_role NOT IN ('engineer', 'observer') THEN
        RAISE EXCEPTION 'Администратор может создавать только инженеров поддержки и наблюдателей' USING ERRCODE = '42501';
    END IF;
    IF length(COALESCE(p_password, '')) < 6 THEN
        RAISE EXCEPTION 'Пароль должен содержать не менее 6 символов';
    END IF;
    INSERT INTO users (login, password_hash, full_name, email, role)
    VALUES (trim(p_login), crypt(p_password, gen_salt('bf')), trim(p_full_name), trim(p_email), p_role)
    RETURNING user_id INTO v_id;
    RETURN v_id;
END $$;

CREATE OR REPLACE FUNCTION sp_set_user_active(p_actor int, p_user_id int, p_active boolean) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    PERFORM fn_require_role(p_actor, ARRAY['head', 'admin']);
    IF p_actor = p_user_id AND NOT p_active THEN
        RAISE EXCEPTION 'Нельзя заблокировать самого себя';
    END IF;
    IF fn_user_role(p_actor) = 'admin'
       AND (SELECT role FROM users WHERE user_id = p_user_id) NOT IN ('engineer', 'observer') THEN
        RAISE EXCEPTION 'Администратор не может изменять учётные записи руководителя и администраторов' USING ERRCODE = '42501';
    END IF;
    UPDATE users SET is_active = p_active WHERE user_id = p_user_id;
END $$;

CREATE OR REPLACE FUNCTION sp_set_source_enabled(p_actor int, p_source_id int, p_enabled boolean) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    PERFORM fn_require_role(p_actor, ARRAY['head', 'admin']);
    UPDATE monitoring_sources SET is_enabled = p_enabled WHERE source_id = p_source_id;
END $$;
