--
-- PostgreSQL database dump
--

\restrict NOhsHOjLX5BV3Dj2WGee8GJu6GeWezAEnJd6hgFOm9uEJcl27coFODMcErARGT7

-- Dumped from database version 16.15 (Debian 16.15-1.pgdg13+2)
-- Dumped by pg_dump version 16.15 (Debian 16.15-1.pgdg13+2)

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: pgcrypto; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA public;


--
-- Name: EXTENSION pgcrypto; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION pgcrypto IS 'cryptographic functions';


--
-- Name: fn_authenticate(text, text); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.fn_authenticate(p_login text, p_password text) RETURNS TABLE(user_id integer, full_name text, role text)
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path TO 'public', 'pg_temp'
    AS $$
    SELECT u.user_id, u.full_name::text, u.role::text
    FROM users u
    WHERE u.login = p_login
      AND u.is_active
      AND u.password_hash = crypt(p_password, u.password_hash)
$$;


--
-- Name: fn_firing_external_ids(integer); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.fn_firing_external_ids(p_source_id integer) RETURNS TABLE(external_id text, fired_at timestamp with time zone)
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path TO 'public', 'pg_temp'
    AS $$
    SELECT a.external_id::text, a.fired_at FROM alerts a
     WHERE a.source_id = p_source_id AND a.status = 'firing'
$$;


--
-- Name: fn_log(integer, integer, text, text, text, text); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.fn_log(p_incident integer, p_user integer, p_type text, p_old text, p_new text, p_details text) RETURNS void
    LANGUAGE sql
    AS $$
    INSERT INTO incident_history (incident_id, user_id, event_type, old_status, new_status, details)
    VALUES (p_incident, p_user, p_type, p_old, p_new, p_details)
$$;


--
-- Name: fn_policy_for(text); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.fn_policy_for(p_severity text) RETURNS integer
    LANGUAGE sql STABLE
    AS $$
    SELECT policy_id FROM sla_policies WHERE severity = p_severity AND is_active
$$;


--
-- Name: fn_require_role(integer, text[]); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.fn_require_role(p_user_id integer, p_roles text[]) RETURNS void
    LANGUAGE plpgsql STABLE
    AS $$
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


--
-- Name: fn_severity_rank(text); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.fn_severity_rank(p_sev text) RETURNS integer
    LANGUAGE sql IMMUTABLE
    AS $$
    SELECT CASE p_sev WHEN 'low' THEN 1 WHEN 'medium' THEN 2 WHEN 'high' THEN 3 WHEN 'critical' THEN 4 ELSE 0 END
$$;


--
-- Name: fn_user_role(integer); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.fn_user_role(p_user_id integer) RETURNS text
    LANGUAGE sql STABLE
    AS $$
    SELECT role::text FROM users WHERE user_id = p_user_id AND is_active
$$;


--
-- Name: ingest_alert(integer, text, text, text, text, text, text, jsonb, timestamp with time zone, timestamp with time zone); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.ingest_alert(p_source_id integer, p_external_id text, p_host text, p_name text, p_severity text, p_status text, p_message text, p_labels jsonb, p_fired_at timestamp with time zone, p_resolved_at timestamp with time zone DEFAULT NULL::timestamp with time zone) RETURNS bigint
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'public', 'pg_temp'
    AS $$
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


--
-- Name: sp_add_comment(integer, integer, text); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.sp_add_comment(p_incident_id integer, p_user_id integer, p_text text) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'public', 'pg_temp'
    AS $$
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


--
-- Name: sp_approve_sla(integer, text, integer, integer, text, text); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.sp_approve_sla(p_user_id integer, p_severity text, p_response_min integer, p_resolve_min integer, p_name text, p_description text) RETURNS integer
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'public', 'pg_temp'
    AS $$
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


--
-- Name: sp_assign_incident(integer, integer, integer, text); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.sp_assign_incident(p_incident_id integer, p_engineer_id integer, p_user_id integer, p_comment text DEFAULT NULL::text) RETURNS integer
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'public', 'pg_temp'
    AS $$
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


--
-- Name: sp_change_status(integer, text, integer, text); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.sp_change_status(p_incident_id integer, p_new_status text, p_user_id integer, p_comment text DEFAULT NULL::text) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'public', 'pg_temp'
    AS $$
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


--
-- Name: sp_check_sla(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.sp_check_sla() RETURNS integer
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'public', 'pg_temp'
    AS $$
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


--
-- Name: sp_create_user(integer, text, text, text, text, text); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.sp_create_user(p_actor integer, p_login text, p_password text, p_full_name text, p_email text, p_role text) RETURNS integer
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'public', 'pg_temp'
    AS $$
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


--
-- Name: sp_generate_report(integer, text, timestamp with time zone, timestamp with time zone, text); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.sp_generate_report(p_user_id integer, p_type text, p_from timestamp with time zone, p_to timestamp with time zone, p_title text DEFAULT NULL::text) RETURNS integer
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'public', 'pg_temp'
    AS $$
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


--
-- Name: sp_register_incident(integer, text, text, text, text); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.sp_register_incident(p_user_id integer, p_title text, p_description text, p_host text, p_severity text) RETURNS integer
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'public', 'pg_temp'
    AS $$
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


--
-- Name: sp_resolve_alert(integer, text, timestamp with time zone); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.sp_resolve_alert(p_source_id integer, p_external_id text, p_resolved_at timestamp with time zone DEFAULT NULL::timestamp with time zone) RETURNS integer
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'public', 'pg_temp'
    AS $$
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


--
-- Name: sp_resolve_missing(integer, text[]); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.sp_resolve_missing(p_source_id integer, p_active_ids text[]) RETURNS integer
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'public', 'pg_temp'
    AS $$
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


--
-- Name: sp_set_source_enabled(integer, integer, boolean); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.sp_set_source_enabled(p_actor integer, p_source_id integer, p_enabled boolean) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'public', 'pg_temp'
    AS $$
BEGIN
    PERFORM fn_require_role(p_actor, ARRAY['head', 'admin']);
    UPDATE monitoring_sources SET is_enabled = p_enabled WHERE source_id = p_source_id;
END $$;


--
-- Name: sp_set_user_active(integer, integer, boolean); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.sp_set_user_active(p_actor integer, p_user_id integer, p_active boolean) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'public', 'pg_temp'
    AS $$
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


--
-- Name: sp_touch_source(integer, text); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.sp_touch_source(p_source_id integer, p_status text) RETURNS void
    LANGUAGE sql SECURITY DEFINER
    SET search_path TO 'public', 'pg_temp'
    AS $$
    UPDATE monitoring_sources
       SET last_poll_at = now(), last_poll_status = left(p_status, 250)
     WHERE source_id = p_source_id
$$;


--
-- Name: trg_alert_au(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.trg_alert_au() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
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


--
-- Name: trg_alert_bi(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.trg_alert_bi() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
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


--
-- Name: trg_assignment_ai(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.trg_assignment_ai() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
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


--
-- Name: trg_assignment_bi(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.trg_assignment_bi() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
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


--
-- Name: trg_history_immutable(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.trg_history_immutable() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    RAISE EXCEPTION 'Журнал истории инцидентов неизменяем (операция % запрещена)', TG_OP
        USING ERRCODE = '42501';
END $$;


--
-- Name: trg_incident_au(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.trg_incident_au() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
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


--
-- Name: trg_incident_bu(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.trg_incident_bu() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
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


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: alerts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.alerts (
    alert_id bigint NOT NULL,
    source_id integer NOT NULL,
    external_id character varying(200) NOT NULL,
    host character varying(120) NOT NULL,
    alert_name character varying(250) NOT NULL,
    severity character varying(10) NOT NULL,
    status character varying(10) DEFAULT 'firing'::character varying NOT NULL,
    message text,
    labels jsonb DEFAULT '{}'::jsonb NOT NULL,
    fired_at timestamp with time zone NOT NULL,
    resolved_at timestamp with time zone,
    received_at timestamp with time zone DEFAULT now() NOT NULL,
    incident_id integer,
    CONSTRAINT alerts_severity_check CHECK (((severity)::text = ANY ((ARRAY['low'::character varying, 'medium'::character varying, 'high'::character varying, 'critical'::character varying])::text[]))),
    CONSTRAINT alerts_status_check CHECK (((status)::text = ANY ((ARRAY['firing'::character varying, 'resolved'::character varying])::text[])))
);


--
-- Name: alerts_alert_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.alerts_alert_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: alerts_alert_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.alerts_alert_id_seq OWNED BY public.alerts.alert_id;


--
-- Name: incident_assignments; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.incident_assignments (
    assignment_id integer NOT NULL,
    incident_id integer NOT NULL,
    engineer_id integer NOT NULL,
    assigned_by integer NOT NULL,
    assigned_at timestamp with time zone DEFAULT now() NOT NULL,
    released_at timestamp with time zone,
    is_current boolean DEFAULT true NOT NULL,
    comment text
);


--
-- Name: incident_assignments_assignment_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.incident_assignments_assignment_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: incident_assignments_assignment_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.incident_assignments_assignment_id_seq OWNED BY public.incident_assignments.assignment_id;


--
-- Name: incident_history; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.incident_history (
    history_id bigint NOT NULL,
    incident_id integer NOT NULL,
    user_id integer,
    event_time timestamp with time zone DEFAULT now() NOT NULL,
    event_type character varying(20) NOT NULL,
    old_status character varying(15),
    new_status character varying(15),
    details text,
    CONSTRAINT incident_history_event_type_check CHECK (((event_type)::text = ANY ((ARRAY['created'::character varying, 'alert_attached'::character varying, 'assigned'::character varying, 'status_changed'::character varying, 'comment'::character varying, 'escalated'::character varying, 'auto_resolved'::character varying, 'sla_breach'::character varying])::text[])))
);


--
-- Name: incident_history_history_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.incident_history_history_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: incident_history_history_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.incident_history_history_id_seq OWNED BY public.incident_history.history_id;


--
-- Name: incidents; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.incidents (
    incident_id integer NOT NULL,
    title character varying(300) NOT NULL,
    description text,
    host character varying(120) NOT NULL,
    status character varying(15) DEFAULT 'new'::character varying NOT NULL,
    policy_id integer NOT NULL,
    created_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    first_response_at timestamp with time zone,
    resolved_at timestamp with time zone,
    closed_at timestamp with time zone,
    resolution text,
    CONSTRAINT incidents_status_check CHECK (((status)::text = ANY ((ARRAY['new'::character varying, 'assigned'::character varying, 'in_progress'::character varying, 'resolved'::character varying, 'closed'::character varying])::text[])))
);


--
-- Name: incidents_incident_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.incidents_incident_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: incidents_incident_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.incidents_incident_id_seq OWNED BY public.incidents.incident_id;


--
-- Name: monitoring_sources; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.monitoring_sources (
    source_id integer NOT NULL,
    name character varying(100) NOT NULL,
    source_type character varying(20) NOT NULL,
    base_url character varying(250) NOT NULL,
    poll_interval_sec integer DEFAULT 30 NOT NULL,
    is_enabled boolean DEFAULT true NOT NULL,
    last_poll_at timestamp with time zone,
    last_poll_status character varying(250),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT monitoring_sources_poll_interval_sec_check CHECK (((poll_interval_sec >= 5) AND (poll_interval_sec <= 3600))),
    CONSTRAINT monitoring_sources_source_type_check CHECK (((source_type)::text = ANY ((ARRAY['zabbix'::character varying, 'prometheus'::character varying])::text[])))
);


--
-- Name: TABLE monitoring_sources; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.monitoring_sources IS 'Zabbix / Prometheus, откуда сборщик получает алерты (опрос API или webhook)';


--
-- Name: monitoring_sources_source_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.monitoring_sources_source_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: monitoring_sources_source_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.monitoring_sources_source_id_seq OWNED BY public.monitoring_sources.source_id;


--
-- Name: reports; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.reports (
    report_id integer NOT NULL,
    title character varying(200) NOT NULL,
    report_type character varying(10) NOT NULL,
    period_start timestamp with time zone NOT NULL,
    period_end timestamp with time zone NOT NULL,
    generated_by integer NOT NULL,
    generated_at timestamp with time zone DEFAULT now() NOT NULL,
    total_incidents integer NOT NULL,
    resolved_incidents integer NOT NULL,
    breached_incidents integer NOT NULL,
    avg_resolve_min numeric(10,1),
    details jsonb DEFAULT '{}'::jsonb NOT NULL,
    CONSTRAINT reports_check CHECK ((period_end > period_start)),
    CONSTRAINT reports_report_type_check CHECK (((report_type)::text = ANY ((ARRAY['daily'::character varying, 'weekly'::character varying, 'monthly'::character varying, 'custom'::character varying])::text[])))
);


--
-- Name: reports_report_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.reports_report_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: reports_report_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.reports_report_id_seq OWNED BY public.reports.report_id;


--
-- Name: sla_policies; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.sla_policies (
    policy_id integer NOT NULL,
    name character varying(100) NOT NULL,
    severity character varying(10) NOT NULL,
    response_minutes integer NOT NULL,
    resolve_minutes integer NOT NULL,
    description text,
    approved_by integer NOT NULL,
    approved_at timestamp with time zone DEFAULT now() NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    CONSTRAINT sla_policies_check CHECK ((resolve_minutes >= response_minutes)),
    CONSTRAINT sla_policies_response_minutes_check CHECK ((response_minutes > 0)),
    CONSTRAINT sla_policies_severity_check CHECK (((severity)::text = ANY ((ARRAY['low'::character varying, 'medium'::character varying, 'high'::character varying, 'critical'::character varying])::text[])))
);


--
-- Name: sla_policies_policy_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.sla_policies_policy_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: sla_policies_policy_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.sla_policies_policy_id_seq OWNED BY public.sla_policies.policy_id;


--
-- Name: users; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.users (
    user_id integer NOT NULL,
    login character varying(50) NOT NULL,
    password_hash text NOT NULL,
    full_name character varying(120) NOT NULL,
    email character varying(120) NOT NULL,
    role character varying(20) NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT users_role_check CHECK (((role)::text = ANY ((ARRAY['head'::character varying, 'admin'::character varying, 'engineer'::character varying, 'observer'::character varying])::text[])))
);


--
-- Name: TABLE users; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.users IS 'Пользователи: руководитель ИТ (head), администратор (admin), инженер (engineer), наблюдатель (observer)';


--
-- Name: COLUMN users.role; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.users.role IS 'Роль определяет набор доступных операций (см. 04_roles.sql)';


--
-- Name: users_user_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.users_user_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: users_user_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.users_user_id_seq OWNED BY public.users.user_id;


--
-- Name: v_alerts_feed; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_alerts_feed AS
 SELECT a.alert_id,
    a.fired_at,
    s.name AS source_name,
    s.source_type,
    a.host,
    a.alert_name,
    a.severity,
    a.status,
    a.message,
    a.resolved_at,
    a.incident_id,
    a.received_at
   FROM (public.alerts a
     JOIN public.monitoring_sources s ON ((s.source_id = a.source_id)));


--
-- Name: v_alerts_hourly; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_alerts_hourly AS
 SELECT (date_trunc('hour'::text, (a.fired_at AT TIME ZONE 'UTC'::text)) AT TIME ZONE 'UTC'::text) AS hour,
    s.source_type,
    count(*) AS alerts
   FROM (public.alerts a
     JOIN public.monitoring_sources s ON ((s.source_id = a.source_id)))
  WHERE (a.fired_at > (now() - '24:00:00'::interval))
  GROUP BY ((date_trunc('hour'::text, (a.fired_at AT TIME ZONE 'UTC'::text)) AT TIME ZONE 'UTC'::text)), s.source_type;


--
-- Name: v_assignments; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_assignments AS
 SELECT a.assignment_id,
    a.incident_id,
    e.full_name AS engineer,
    m.full_name AS assigned_by,
    a.assigned_at,
    a.released_at,
    a.is_current,
    a.comment
   FROM ((public.incident_assignments a
     JOIN public.users e ON ((e.user_id = a.engineer_id)))
     JOIN public.users m ON ((m.user_id = a.assigned_by)));


--
-- Name: v_incident_board; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_incident_board AS
 SELECT incident_id,
    title,
    host,
    severity,
    status,
    created_at,
    response_deadline,
    resolve_deadline,
    first_response_at,
    resolved_at,
    closed_at,
    response_breached,
    resolve_breached,
    policy_name,
    engineer_id,
    engineer,
    alerts_count,
    description,
    resolution,
        CASE
            WHEN (response_breached OR resolve_breached) THEN 'breached'::text
            WHEN ((status)::text = ANY ((ARRAY['resolved'::character varying, 'closed'::character varying])::text[])) THEN 'ok'::text
            WHEN (now() > (created_at + ((resolve_deadline - created_at) * (0.8)::double precision))) THEN 'warning'::text
            ELSE 'ok'::text
        END AS sla_state
   FROM ( SELECT i.incident_id,
            i.title,
            i.host,
            p.severity,
            i.status,
            i.created_at,
            (i.created_at + make_interval(mins => p.response_minutes)) AS response_deadline,
            (i.created_at + make_interval(mins => p.resolve_minutes)) AS resolve_deadline,
            i.first_response_at,
            i.resolved_at,
            i.closed_at,
            (COALESCE(i.first_response_at, i.resolved_at, now()) > (i.created_at + make_interval(mins => p.response_minutes))) AS response_breached,
            (COALESCE(i.resolved_at, now()) > (i.created_at + make_interval(mins => p.resolve_minutes))) AS resolve_breached,
            p.name AS policy_name,
            a.engineer_id,
            u.full_name AS engineer,
            ( SELECT count(*) AS count
                   FROM public.alerts al
                  WHERE (al.incident_id = i.incident_id)) AS alerts_count,
            i.description,
            i.resolution
           FROM (((public.incidents i
             JOIN public.sla_policies p ON ((p.policy_id = i.policy_id)))
             LEFT JOIN public.incident_assignments a ON (((a.incident_id = i.incident_id) AND a.is_current)))
             LEFT JOIN public.users u ON ((u.user_id = a.engineer_id)))) b;


--
-- Name: v_dashboard_kpi; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_dashboard_kpi AS
 SELECT ( SELECT count(*) AS count
           FROM public.incidents
          WHERE ((incidents.status)::text = ANY ((ARRAY['new'::character varying, 'assigned'::character varying, 'in_progress'::character varying])::text[]))) AS open_incidents,
    ( SELECT count(*) AS count
           FROM public.v_incident_board
          WHERE (((v_incident_board.status)::text = ANY ((ARRAY['new'::character varying, 'assigned'::character varying, 'in_progress'::character varying])::text[])) AND ((v_incident_board.severity)::text = 'critical'::text))) AS critical_open,
    ( SELECT count(*) AS count
           FROM public.v_incident_board
          WHERE (((v_incident_board.status)::text = ANY ((ARRAY['new'::character varying, 'assigned'::character varying, 'in_progress'::character varying])::text[])) AND (v_incident_board.sla_state = 'breached'::text))) AS breached_open,
    ( SELECT count(*) AS count
           FROM public.incidents
          WHERE ((incidents.status)::text = 'new'::text)) AS unassigned,
    ( SELECT count(*) AS count
           FROM public.alerts
          WHERE ((alerts.status)::text = 'firing'::text)) AS firing_alerts,
    ( SELECT count(*) AS count
           FROM public.alerts
          WHERE (alerts.received_at > (now() - '01:00:00'::interval))) AS alerts_last_hour,
    ( SELECT count(*) AS count
           FROM public.incidents
          WHERE (incidents.created_at > (now() - '24:00:00'::interval))) AS incidents_24h,
    ( SELECT round(((100.0 * (count(*) FILTER (WHERE (NOT (v_incident_board.response_breached OR v_incident_board.resolve_breached))))::numeric) / (NULLIF(count(*), 0))::numeric), 1) AS round
           FROM public.v_incident_board
          WHERE (((v_incident_board.status)::text = ANY ((ARRAY['resolved'::character varying, 'closed'::character varying])::text[])) AND (v_incident_board.created_at > (now() - '30 days'::interval)))) AS sla_compliance_30d;


--
-- Name: v_engineer_load; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_engineer_load AS
 SELECT u.user_id,
    u.full_name,
    u.is_active,
    count(b.incident_id) FILTER (WHERE ((b.status)::text = ANY ((ARRAY['assigned'::character varying, 'in_progress'::character varying])::text[]))) AS open_incidents,
    count(b.incident_id) FILTER (WHERE (((b.status)::text = ANY ((ARRAY['resolved'::character varying, 'closed'::character varying])::text[])) AND (b.resolved_at > (now() - '30 days'::interval)))) AS resolved_30d,
    round(avg((EXTRACT(epoch FROM (b.resolved_at - b.created_at)) / (60)::numeric)) FILTER (WHERE (b.resolved_at > (now() - '30 days'::interval))), 1) AS avg_resolve_min,
    count(b.incident_id) FILTER (WHERE (b.response_breached OR b.resolve_breached)) AS sla_breached
   FROM (public.users u
     LEFT JOIN public.v_incident_board b ON ((b.engineer_id = u.user_id)))
  WHERE ((u.role)::text = 'engineer'::text)
  GROUP BY u.user_id, u.full_name, u.is_active;


--
-- Name: v_incident_history; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_incident_history AS
 SELECT h.history_id,
    h.incident_id,
    h.event_time,
    h.event_type,
    h.old_status,
    h.new_status,
    h.details,
    COALESCE(u.full_name, 'Система'::character varying) AS author
   FROM (public.incident_history h
     LEFT JOIN public.users u ON ((u.user_id = h.user_id)));


--
-- Name: v_rep_incidents_by_source; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_rep_incidents_by_source AS
 SELECT DISTINCT s.source_id,
    s.name AS source_name,
    s.source_type,
    b.incident_id,
    b.title,
    b.host,
    b.severity,
    b.status,
    b.engineer,
    b.created_at
   FROM ((public.alerts a
     JOIN public.monitoring_sources s ON ((s.source_id = a.source_id)))
     JOIN public.v_incident_board b ON ((b.incident_id = a.incident_id)));


--
-- Name: v_rep_unassigned; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_rep_unassigned AS
 SELECT incident_id,
    title,
    host,
    severity,
    status,
    created_at,
    (round((EXTRACT(epoch FROM (now() - created_at)) / (60)::numeric)))::integer AS waiting_min,
    response_deadline
   FROM public.v_incident_board b
  WHERE (((status)::text = 'new'::text) AND (engineer_id IS NULL));


--
-- Name: v_reports; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_reports AS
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
   FROM (public.reports r
     JOIN public.users u ON ((u.user_id = r.generated_by)));


--
-- Name: v_sla_breaches; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_sla_breaches AS
 SELECT incident_id,
    title,
    host,
    severity,
    status,
    engineer,
    created_at,
    response_deadline,
    resolve_deadline,
        CASE
            WHEN response_breached THEN (round((EXTRACT(epoch FROM (COALESCE(first_response_at, resolved_at, now()) - response_deadline)) / (60)::numeric)))::integer
            ELSE NULL::integer
        END AS response_overdue_min,
        CASE
            WHEN resolve_breached THEN (round((EXTRACT(epoch FROM (COALESCE(resolved_at, now()) - resolve_deadline)) / (60)::numeric)))::integer
            ELSE NULL::integer
        END AS resolve_overdue_min
   FROM public.v_incident_board b
  WHERE (response_breached OR resolve_breached);


--
-- Name: v_sla_policies_all; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_sla_policies_all AS
 SELECT p.policy_id,
    p.name,
    p.severity,
    p.response_minutes,
    p.resolve_minutes,
    p.description,
    u.full_name AS approved_by,
    p.approved_at,
    p.is_active
   FROM (public.sla_policies p
     JOIN public.users u ON ((u.user_id = p.approved_by)));


--
-- Name: v_sla_summary; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_sla_summary AS
 SELECT p.policy_id,
    p.name,
    p.severity,
    p.response_minutes,
    p.resolve_minutes,
    p.description,
    count(b.incident_id) AS total_incidents,
    count(b.incident_id) FILTER (WHERE (NOT (b.response_breached OR b.resolve_breached))) AS in_sla,
    count(b.incident_id) FILTER (WHERE (b.response_breached OR b.resolve_breached)) AS breached,
    round(((100.0 * (count(b.incident_id) FILTER (WHERE (NOT (b.response_breached OR b.resolve_breached))))::numeric) / (NULLIF(count(b.incident_id), 0))::numeric), 1) AS compliance_pct
   FROM (public.sla_policies p
     LEFT JOIN public.v_incident_board b ON ((((b.severity)::text = (p.severity)::text) AND (b.created_at > (now() - '30 days'::interval)))))
  WHERE p.is_active
  GROUP BY p.policy_id, p.name, p.severity, p.response_minutes, p.resolve_minutes, p.description;


--
-- Name: v_sources; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_sources AS
 SELECT source_id,
    name,
    source_type,
    base_url,
    poll_interval_sec,
    is_enabled,
    last_poll_at,
    last_poll_status,
    ( SELECT count(*) AS count
           FROM public.alerts a
          WHERE (a.source_id = s.source_id)) AS alerts_total,
    ( SELECT count(*) AS count
           FROM public.alerts a
          WHERE ((a.source_id = s.source_id) AND ((a.status)::text = 'firing'::text))) AS alerts_firing,
    ( SELECT max(a.fired_at) AS max
           FROM public.alerts a
          WHERE (a.source_id = s.source_id)) AS last_alert_at
   FROM public.monitoring_sources s;


--
-- Name: v_users_public; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_users_public AS
 SELECT user_id,
    login,
    full_name,
    email,
    role,
    is_active,
    created_at
   FROM public.users;


--
-- Name: alerts alert_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.alerts ALTER COLUMN alert_id SET DEFAULT nextval('public.alerts_alert_id_seq'::regclass);


--
-- Name: incident_assignments assignment_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.incident_assignments ALTER COLUMN assignment_id SET DEFAULT nextval('public.incident_assignments_assignment_id_seq'::regclass);


--
-- Name: incident_history history_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.incident_history ALTER COLUMN history_id SET DEFAULT nextval('public.incident_history_history_id_seq'::regclass);


--
-- Name: incidents incident_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.incidents ALTER COLUMN incident_id SET DEFAULT nextval('public.incidents_incident_id_seq'::regclass);


--
-- Name: monitoring_sources source_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.monitoring_sources ALTER COLUMN source_id SET DEFAULT nextval('public.monitoring_sources_source_id_seq'::regclass);


--
-- Name: reports report_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.reports ALTER COLUMN report_id SET DEFAULT nextval('public.reports_report_id_seq'::regclass);


--
-- Name: sla_policies policy_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sla_policies ALTER COLUMN policy_id SET DEFAULT nextval('public.sla_policies_policy_id_seq'::regclass);


--
-- Name: users user_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users ALTER COLUMN user_id SET DEFAULT nextval('public.users_user_id_seq'::regclass);


--
-- Name: alerts alerts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.alerts
    ADD CONSTRAINT alerts_pkey PRIMARY KEY (alert_id);


--
-- Name: incident_assignments incident_assignments_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.incident_assignments
    ADD CONSTRAINT incident_assignments_pkey PRIMARY KEY (assignment_id);


--
-- Name: incident_history incident_history_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.incident_history
    ADD CONSTRAINT incident_history_pkey PRIMARY KEY (history_id);


--
-- Name: incidents incidents_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.incidents
    ADD CONSTRAINT incidents_pkey PRIMARY KEY (incident_id);


--
-- Name: monitoring_sources monitoring_sources_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.monitoring_sources
    ADD CONSTRAINT monitoring_sources_name_key UNIQUE (name);


--
-- Name: monitoring_sources monitoring_sources_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.monitoring_sources
    ADD CONSTRAINT monitoring_sources_pkey PRIMARY KEY (source_id);


--
-- Name: reports reports_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.reports
    ADD CONSTRAINT reports_pkey PRIMARY KEY (report_id);


--
-- Name: sla_policies sla_policies_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sla_policies
    ADD CONSTRAINT sla_policies_pkey PRIMARY KEY (policy_id);


--
-- Name: alerts uq_alert_event; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.alerts
    ADD CONSTRAINT uq_alert_event UNIQUE (source_id, external_id, fired_at);


--
-- Name: users users_email_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_email_key UNIQUE (email);


--
-- Name: users users_login_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_login_key UNIQUE (login);


--
-- Name: users users_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (user_id);


--
-- Name: ix_alerts_fired; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_alerts_fired ON public.alerts USING btree (fired_at DESC);


--
-- Name: ix_alerts_host; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_alerts_host ON public.alerts USING btree (host, alert_name);


--
-- Name: ix_alerts_incident; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_alerts_incident ON public.alerts USING btree (incident_id);


--
-- Name: ix_alerts_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_alerts_status ON public.alerts USING btree (status);


--
-- Name: ix_assignment_engineer; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_assignment_engineer ON public.incident_assignments USING btree (engineer_id);


--
-- Name: ix_history_incident; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_history_incident ON public.incident_history USING btree (incident_id, event_time);


--
-- Name: ix_incidents_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_incidents_created ON public.incidents USING btree (created_at DESC);


--
-- Name: ix_incidents_host; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_incidents_host ON public.incidents USING btree (host);


--
-- Name: ix_incidents_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_incidents_status ON public.incidents USING btree (status);


--
-- Name: ix_reports_period; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_reports_period ON public.reports USING btree (period_start DESC);


--
-- Name: ux_assignment_current; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ux_assignment_current ON public.incident_assignments USING btree (incident_id) WHERE is_current;


--
-- Name: ux_sla_active_per_severity; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ux_sla_active_per_severity ON public.sla_policies USING btree (severity) WHERE is_active;


--
-- Name: alerts trg_alert_after_update; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_alert_after_update AFTER UPDATE ON public.alerts FOR EACH ROW EXECUTE FUNCTION public.trg_alert_au();


--
-- Name: alerts trg_alert_before_insert; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_alert_before_insert BEFORE INSERT ON public.alerts FOR EACH ROW EXECUTE FUNCTION public.trg_alert_bi();


--
-- Name: incident_assignments trg_assignment_after_insert; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_assignment_after_insert AFTER INSERT ON public.incident_assignments FOR EACH ROW EXECUTE FUNCTION public.trg_assignment_ai();


--
-- Name: incident_assignments trg_assignment_before_insert; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_assignment_before_insert BEFORE INSERT ON public.incident_assignments FOR EACH ROW EXECUTE FUNCTION public.trg_assignment_bi();


--
-- Name: incident_history trg_history_no_change; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_history_no_change BEFORE DELETE OR UPDATE ON public.incident_history FOR EACH ROW EXECUTE FUNCTION public.trg_history_immutable();


--
-- Name: incidents trg_incident_after_update; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_incident_after_update AFTER UPDATE ON public.incidents FOR EACH ROW EXECUTE FUNCTION public.trg_incident_au();


--
-- Name: incidents trg_incident_before_update; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_incident_before_update BEFORE UPDATE ON public.incidents FOR EACH ROW EXECUTE FUNCTION public.trg_incident_bu();


--
-- Name: alerts alerts_incident_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.alerts
    ADD CONSTRAINT alerts_incident_id_fkey FOREIGN KEY (incident_id) REFERENCES public.incidents(incident_id);


--
-- Name: alerts alerts_source_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.alerts
    ADD CONSTRAINT alerts_source_id_fkey FOREIGN KEY (source_id) REFERENCES public.monitoring_sources(source_id);


--
-- Name: incident_assignments incident_assignments_assigned_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.incident_assignments
    ADD CONSTRAINT incident_assignments_assigned_by_fkey FOREIGN KEY (assigned_by) REFERENCES public.users(user_id);


--
-- Name: incident_assignments incident_assignments_engineer_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.incident_assignments
    ADD CONSTRAINT incident_assignments_engineer_id_fkey FOREIGN KEY (engineer_id) REFERENCES public.users(user_id);


--
-- Name: incident_assignments incident_assignments_incident_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.incident_assignments
    ADD CONSTRAINT incident_assignments_incident_id_fkey FOREIGN KEY (incident_id) REFERENCES public.incidents(incident_id);


--
-- Name: incident_history incident_history_incident_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.incident_history
    ADD CONSTRAINT incident_history_incident_id_fkey FOREIGN KEY (incident_id) REFERENCES public.incidents(incident_id);


--
-- Name: incident_history incident_history_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.incident_history
    ADD CONSTRAINT incident_history_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(user_id);


--
-- Name: incidents incidents_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.incidents
    ADD CONSTRAINT incidents_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(user_id);


--
-- Name: incidents incidents_policy_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.incidents
    ADD CONSTRAINT incidents_policy_id_fkey FOREIGN KEY (policy_id) REFERENCES public.sla_policies(policy_id);


--
-- Name: reports reports_generated_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.reports
    ADD CONSTRAINT reports_generated_by_fkey FOREIGN KEY (generated_by) REFERENCES public.users(user_id);


--
-- Name: sla_policies sla_policies_approved_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sla_policies
    ADD CONSTRAINT sla_policies_approved_by_fkey FOREIGN KEY (approved_by) REFERENCES public.users(user_id);


--
-- PostgreSQL database dump complete
--

\unrestrict NOhsHOjLX5BV3Dj2WGee8GJu6GeWezAEnJd6hgFOm9uEJcl27coFODMcErARGT7

