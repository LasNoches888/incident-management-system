-- =====================================================================
--  05_seed.sql — начальное наполнение (запускать от суперпользователя)
--
--  Данные синтетические, но согласованные: хронология, SLA, назначения,
--  история и алерты связаны между собой так же, как в «боевом» потоке.
--  Загрузка детерминирована (setseed), на момент загрузки данные охватывают
--  последние 45 суток.
--
--  Итоговые объёмы:  users 12, monitoring_sources 6, sla_policies 6,
--  incidents 140, alerts ~200, incident_assignments ~155,
--  incident_history ~1000, reports 53.
-- =====================================================================

-- на время загрузки отключаем пользовательские триггеры (история пишется явно, с «прошлыми» датами)
SET session_replication_role = replica;

-- ---------------------------------------------------------------------
-- Пользователи (учебные пароли: <роль>123)
-- ---------------------------------------------------------------------
INSERT INTO users (login, password_hash, full_name, email, role) VALUES
 ('head',       crypt('head123',     gen_salt('bf')), 'Соколов Игорь Викторович',   'sokolov@corp.local',    'head'),
 ('admin',      crypt('admin123',    gen_salt('bf')), 'Козлова Мария Сергеевна',    'kozlova@corp.local',    'admin'),
 ('admin2',     crypt('admin123',    gen_salt('bf')), 'Романов Дмитрий Олегович',   'romanov@corp.local',    'admin'),
 ('engineer',   crypt('engineer123', gen_salt('bf')), 'Петров Алексей Николаевич',  'petrov@corp.local',     'engineer'),
 ('smirnov',    crypt('engineer123', gen_salt('bf')), 'Смирнов Олег Андреевич',     'smirnov@corp.local',    'engineer'),
 ('volkov',     crypt('engineer123', gen_salt('bf')), 'Волков Сергей Игоревич',     'volkov@corp.local',     'engineer'),
 ('fedorova',   crypt('engineer123', gen_salt('bf')), 'Фёдорова Елена Павловна',    'fedorova@corp.local',   'engineer'),
 ('orlov',      crypt('engineer123', gen_salt('bf')), 'Орлов Максим Денисович',     'orlov@corp.local',      'engineer'),
 ('kuznetsova', crypt('engineer123', gen_salt('bf')), 'Кузнецова Анна Михайловна',  'kuznetsova@corp.local', 'engineer'),
 ('observer',   crypt('observer123', gen_salt('bf')), 'Никитин Павел Андреевич',    'nikitin@corp.local',    'observer'),
 ('observer2',  crypt('observer123', gen_salt('bf')), 'Захарова Ирина Львовна',     'zakharova@corp.local',  'observer'),
 ('observer3',  crypt('observer123', gen_salt('bf')), 'Беляев Артём Ильич',         'belyaev@corp.local',    'observer');

-- ---------------------------------------------------------------------
-- Источники мониторинга (1 и 2 — «живые», их опрашивает сборщик)
-- ---------------------------------------------------------------------
INSERT INTO monitoring_sources (name, source_type, base_url, poll_interval_sec, is_enabled) VALUES
 ('Zabbix (основной)',          'zabbix',     'http://zabbix-web:8080/api_jsonrpc.php', 30, TRUE),
 ('Prometheus (основной)',      'prometheus', 'http://prometheus:9090',                 15, TRUE),
 ('Zabbix DMZ (архив)',         'zabbix',     'http://10.10.1.5/zabbix/api_jsonrpc.php', 60, FALSE),
 ('Prometheus Edge (архив)',    'prometheus', 'http://10.10.2.5:9090',                  60, FALSE),
 ('Zabbix филиал (архив)',      'zabbix',     'http://10.20.1.5/zabbix/api_jsonrpc.php', 60, FALSE),
 ('Prometheus Kubernetes (архив)', 'prometheus', 'http://10.30.1.5:9090',               60, FALSE);

-- ---------------------------------------------------------------------
-- Политики SLA: две устаревшие версии и четыре действующие
-- ---------------------------------------------------------------------
INSERT INTO sla_policies (name, severity, response_minutes, resolve_minutes, description, approved_by, approved_at, is_active) VALUES
 ('SLA v1: критический', 'critical', 30,  120,  'Первая редакция регламента (устарела)',
        (SELECT user_id FROM users WHERE login = 'head'), now() - interval '120 days', FALSE),
 ('SLA v1: высокий',     'high',      60,  480,  'Первая редакция регламента (устарела)',
        (SELECT user_id FROM users WHERE login = 'head'), now() - interval '120 days', FALSE),
 ('SLA: критический',    'critical',   5,   60,  'Полный отказ сервиса или хоста; круглосуточная реакция',
        (SELECT user_id FROM users WHERE login = 'head'), now() - interval '60 days', TRUE),
 ('SLA: высокий',        'high',      15,  240,  'Серьёзная деградация сервиса',
        (SELECT user_id FROM users WHERE login = 'head'), now() - interval '60 days', TRUE),
 ('SLA: средний',        'medium',    60, 1440,  'Ограниченное влияние на пользователей',
        (SELECT user_id FROM users WHERE login = 'head'), now() - interval '60 days', TRUE),
 ('SLA: низкий',         'low',      240, 4320,  'Плановое обслуживание и информационные события',
        (SELECT user_id FROM users WHERE login = 'head'), now() - interval '60 days', TRUE);

-- ---------------------------------------------------------------------
-- Инциденты, алерты, назначения и история
-- ---------------------------------------------------------------------
DO $seed$
DECLARE
    n_inc    CONSTANT int := 140;
    span_min CONSTANT double precision := 45 * 24 * 60;

    hosts  text[] := ARRAY['srv-web-01', 'srv-web-02', 'srv-db-01', 'srv-db-02', 'srv-app-01',
                           'srv-app-02', 'srv-mail-01', 'srv-files-01', 'srv-proxy-01', 'srv-backup-01'];
    z_names text[] := ARRAY['Загрузка CPU выше 90% в течение 5 минут', 'Мало свободного места на диске / (менее 10%)',
                            'Недоступен Zabbix-агент', 'Использование памяти выше 90%', 'Хост недоступен по ICMP',
                            'Служба nginx остановлена', 'Слишком много соединений PostgreSQL',
                            'Высокая загрузка swap', 'Сертификат SSL истекает менее чем через 14 дней',
                            'Ошибки на сетевом интерфейсе'];
    z_sev   text[] := ARRAY['high', 'high', 'medium', 'medium', 'critical', 'high', 'high', 'low', 'low', 'medium'];
    p_names text[] := ARRAY['HighCpuUsage', 'DiskAlmostFull', 'InstanceDown', 'HighMemoryUsage', 'HighRequestLatency',
                            'HighErrorRate5xx', 'NodeNetworkErrors', 'DiskIOWaitHigh', 'TargetScrapeSlow', 'ContainerRestartLoop'];
    p_sev   text[] := ARRAY['medium', 'critical', 'critical', 'medium', 'high', 'high', 'low', 'medium', 'low', 'high'];
    resolutions text[] := ARRAY['Перезапущена служба, нагрузка пришла в норму',
                                'Очищен каталог /var/log, освобождено 12 ГБ',
                                'Увеличен лимит соединений, проблема устранена',
                                'Перезагружен хост, доступность восстановлена',
                                'Заменён сетевой кабель, ошибки прекратились',
                                'Ложное срабатывание: скорректирован порог триггера',
                                'Обновлён сертификат, срок действия продлён',
                                'Перезапущен контейнер, ошибки прекратились',
                                'Оптимизирован запрос, нагрузка на БД снижена'];
    comments text[] := ARRAY['Начал диагностику, проверяю журналы',
                             'Причина найдена, готовлю исправление',
                             'Связался с владельцем сервиса, ждём окно для перезапуска',
                             'Проблема воспроизводится периодически, наблюдаю',
                             'Требуется доступ к серверу, запросил у администратора'];

    admin_ids int[];
    eng_ids   int[];

    i int; k int; n_alerts int; idx int;
    is_zbx boolean; is_manual boolean; slow boolean; reassigned boolean;
    v_src int; v_host text; v_name text; v_sev text;
    v_pol int; v_resp int; v_resv int;
    age double precision; r double precision;
    a_off double precision; s_off double precision; r_off double precision; c_off double precision;
    f_off double precision;
    v_created timestamptz; v_status text;
    v_inc int; v_eng int; v_eng2 int; v_adm int;
    v_eng_name text; v_eng2_name text; v_res text;
    v_fired timestamptz; v_astatus text; v_ares timestamptz; v_ext text; v_labels jsonb;
BEGIN
    SELECT array_agg(user_id ORDER BY user_id) INTO admin_ids FROM users WHERE role IN ('admin', 'head');
    SELECT array_agg(user_id ORDER BY user_id) INTO eng_ids   FROM users WHERE role = 'engineer';
    PERFORM setseed(0.42);

    FOR i IN 1..n_inc LOOP
        -- возраст инцидента в минутах: от ~45 суток до нескольких минут
        age       := span_min * power((n_inc - i)::double precision / n_inc, 1.7) + 3 + random() * 20;   -- к «сейчас» события плотнее
        v_created := now() - age * interval '1 minute';
        is_manual := random() < 0.12;
        is_zbx    := random() < 0.5;

        IF is_zbx THEN
            idx   := 1 + floor(random() * array_length(z_names, 1))::int;
            v_name := z_names[idx];  v_sev := z_sev[idx];
            v_src := (ARRAY[1, 1, 1, 3, 5])[1 + floor(random() * 5)::int];
        ELSE
            idx   := 1 + floor(random() * array_length(p_names, 1))::int;
            v_name := p_names[idx];  v_sev := p_sev[idx];
            v_src := (ARRAY[2, 2, 2, 4, 6])[1 + floor(random() * 5)::int];
        END IF;
        v_host := hosts[1 + floor(random() * array_length(hosts, 1))::int];

        SELECT policy_id, response_minutes, resolve_minutes
          INTO v_pol, v_resp, v_resv
          FROM sla_policies WHERE severity = v_sev AND is_active;

        -- итоговый статус зависит от возраста инцидента
        r := random();
        IF age < 120 THEN
            v_status := CASE WHEN r < 0.35 THEN 'new' WHEN r < 0.65 THEN 'assigned' ELSE 'in_progress' END;
        ELSIF age < 1440 THEN
            v_status := CASE WHEN r < 0.03 THEN 'new' WHEN r < 0.08 THEN 'assigned' WHEN r < 0.18 THEN 'in_progress'
                             WHEN r < 0.45 THEN 'resolved' ELSE 'closed' END;
        ELSE                                         -- давно застрявших открытых инцидентов немного
            v_status := CASE WHEN r < 0.01 THEN 'new' WHEN r < 0.02 THEN 'assigned' WHEN r < 0.04 THEN 'in_progress'
                             WHEN r < 0.35 THEN 'resolved' ELSE 'closed' END;
        END IF;

        -- временная шкала в минутах от создания (≈12% «медленных» инцидентов нарушают SLA)
        slow  := random() < 0.12;
        a_off := LEAST(v_resp * (0.05 + random() * 0.5) * (CASE WHEN slow THEN 3 ELSE 1 END), age * 0.25);
        s_off := a_off + LEAST(v_resp * (0.02 + random() * 0.4) * (CASE WHEN slow THEN 3 ELSE 1 END), age * 0.25);
        r_off := GREATEST(s_off + 2,
                          LEAST(v_resv * (CASE WHEN random() < 0.12 THEN 1.1 + random() * 0.7
                                               ELSE 0.15 + random() * 0.8 END),
                                age * 0.9));
        c_off := GREATEST(r_off + 1, LEAST(r_off + 30 + random() * 600, age * 0.98));

        v_eng  := eng_ids[1 + floor(random() * array_length(eng_ids, 1))::int];
        v_adm  := admin_ids[1 + floor(random() * array_length(admin_ids, 1))::int];
        v_res  := resolutions[1 + floor(random() * array_length(resolutions, 1))::int];
        SELECT full_name INTO v_eng_name FROM users WHERE user_id = v_eng;

        INSERT INTO incidents (title, description, host, status, policy_id, created_by, created_at,
                               first_response_at, resolved_at, closed_at, resolution)
        VALUES (v_name || ' на ' || v_host,
                CASE WHEN is_manual THEN format('Заявка пользователя: «%s» (%s)', v_name, v_host)
                     ELSE format('Автоматически создан по алерту «%s», хост %s', v_name, v_host) END,
                v_host, v_status, v_pol,
                CASE WHEN is_manual THEN v_adm END,
                v_created,
                CASE WHEN v_status IN ('in_progress', 'resolved', 'closed') THEN v_created + s_off * interval '1 minute' END,
                CASE WHEN v_status IN ('resolved', 'closed') THEN v_created + r_off * interval '1 minute' END,
                CASE WHEN v_status = 'closed' THEN v_created + c_off * interval '1 minute' END,
                CASE WHEN v_status IN ('resolved', 'closed') THEN v_res END)
        RETURNING incident_id INTO v_inc;

        -- создание
        INSERT INTO incident_history (incident_id, user_id, event_time, event_type, new_status, details)
        VALUES (v_inc, CASE WHEN is_manual THEN v_adm END, v_created, 'created', 'new',
                CASE WHEN is_manual THEN 'Зарегистрирован вручную' ELSE 'Автоматически создан из алерта мониторинга' END);

        -- алерты (ручные заявки алертов не имеют)
        IF NOT is_manual THEN
            n_alerts := 1 + floor(random() * random() * 4)::int;
            FOR k IN 1..n_alerts LOOP
                f_off := CASE WHEN k = 1 THEN 0
                              ELSE random() * LEAST(age * 0.6, CASE WHEN v_status IN ('resolved', 'closed') THEN r_off * 0.9 ELSE age END) END;
                v_fired := v_created + f_off * interval '1 minute';

                IF v_status IN ('resolved', 'closed') THEN
                    v_astatus := 'resolved';
                    v_ares    := v_created + r_off * interval '1 minute';
                ELSIF k < n_alerts THEN
                    v_astatus := 'resolved';
                    v_ares    := LEAST(v_fired + (1 + random() * 10) * interval '1 minute', now());
                ELSE
                    v_astatus := 'firing';
                    v_ares    := NULL;
                END IF;

                IF is_zbx THEN
                    v_ext := (500000 + i * 10 + k)::text;
                    v_labels := jsonb_build_object('host', v_host, 'eventid', v_ext, 'severity', v_sev);
                ELSE
                    v_ext := substr(md5(v_host || v_name || i::text || k::text), 1, 16);
                    v_labels := jsonb_build_object('alertname', v_name, 'host', v_host, 'severity', v_sev, 'job', 'node');
                END IF;

                INSERT INTO alerts (source_id, external_id, host, alert_name, severity, status, message,
                                    labels, fired_at, resolved_at, received_at, incident_id)
                VALUES (v_src, v_ext, v_host, v_name, v_sev, v_astatus,
                        format('%s (значение %s)', v_name, round((70 + random() * 30)::numeric, 1)),
                        v_labels, v_fired, v_ares, v_fired + interval '3 seconds', v_inc);

                IF k > 1 THEN
                    INSERT INTO incident_history (incident_id, event_time, event_type, details)
                    VALUES (v_inc, v_fired, 'alert_attached',
                            format('Повторный алерт источника #%s (%s), критичность %s', v_src, v_ext, v_sev));
                END IF;
            END LOOP;
        END IF;

        -- назначение исполнителя (в ~15% случаев — с переназначением)
        IF v_status <> 'new' THEN
            reassigned := random() < 0.15;
            IF reassigned THEN
                v_eng2 := CASE WHEN v_eng = eng_ids[1] THEN eng_ids[2] ELSE eng_ids[1] END;
                SELECT full_name INTO v_eng2_name FROM users WHERE user_id = v_eng2;
                INSERT INTO incident_assignments (incident_id, engineer_id, assigned_by, assigned_at, released_at, is_current, comment)
                VALUES (v_inc, v_eng2, v_adm, v_created + a_off * 0.5 * interval '1 minute',
                        v_created + a_off * interval '1 minute', FALSE, 'Первичное назначение');
                INSERT INTO incident_history (incident_id, user_id, event_time, event_type, details)
                VALUES (v_inc, v_adm, v_created + a_off * 0.5 * interval '1 minute', 'assigned',
                        'Назначен исполнитель: ' || v_eng2_name || '. Первичное назначение');
                INSERT INTO incident_history (incident_id, user_id, event_time, event_type, old_status, new_status)
                VALUES (v_inc, v_adm, v_created + a_off * 0.5 * interval '1 minute', 'status_changed', 'new', 'assigned');
                INSERT INTO incident_assignments (incident_id, engineer_id, assigned_by, assigned_at, is_current, comment)
                VALUES (v_inc, v_eng, v_adm, v_created + a_off * interval '1 minute', TRUE, 'Переназначение: прежний исполнитель занят');
                INSERT INTO incident_history (incident_id, user_id, event_time, event_type, details)
                VALUES (v_inc, v_adm, v_created + a_off * interval '1 minute', 'assigned',
                        'Назначен исполнитель: ' || v_eng_name || '. Переназначение: прежний исполнитель занят');
            ELSE
                INSERT INTO incident_assignments (incident_id, engineer_id, assigned_by, assigned_at, is_current)
                VALUES (v_inc, v_eng, v_adm, v_created + a_off * interval '1 minute', TRUE);
                INSERT INTO incident_history (incident_id, user_id, event_time, event_type, details)
                VALUES (v_inc, v_adm, v_created + a_off * interval '1 minute', 'assigned',
                        'Назначен исполнитель: ' || v_eng_name);
                INSERT INTO incident_history (incident_id, user_id, event_time, event_type, old_status, new_status)
                VALUES (v_inc, v_adm, v_created + a_off * interval '1 minute', 'status_changed', 'new', 'assigned');
            END IF;
        END IF;

        -- взят в работу
        IF v_status IN ('in_progress', 'resolved', 'closed') THEN
            INSERT INTO incident_history (incident_id, user_id, event_time, event_type, old_status, new_status, details)
            VALUES (v_inc, v_eng, v_created + s_off * interval '1 minute', 'status_changed', 'assigned', 'in_progress', NULL);
            IF random() < 0.6 THEN
                INSERT INTO incident_history (incident_id, user_id, event_time, event_type, details)
                VALUES (v_inc, v_eng, v_created + (s_off + 1) * interval '1 minute', 'comment',
                        comments[1 + floor(random() * array_length(comments, 1))::int]);
            END IF;
        END IF;

        -- устранён / закрыт
        IF v_status IN ('resolved', 'closed') THEN
            INSERT INTO incident_history (incident_id, user_id, event_time, event_type, old_status, new_status, details)
            VALUES (v_inc, v_eng, v_created + r_off * interval '1 minute', 'status_changed', 'in_progress', 'resolved', v_res);
        END IF;
        IF v_status = 'closed' THEN
            INSERT INTO incident_history (incident_id, user_id, event_time, event_type, old_status, new_status, details)
            VALUES (v_inc, v_adm, v_created + c_off * interval '1 minute', 'status_changed', 'resolved', 'closed',
                    'Подтверждено, инцидент закрыт');
        END IF;

        -- факты нарушения SLA (по тем же правилам, что и представление v_incident_board)
        IF (CASE WHEN v_status IN ('in_progress', 'resolved', 'closed') THEN s_off ELSE age END) > v_resp THEN
            INSERT INTO incident_history (incident_id, event_time, event_type, details)
            VALUES (v_inc, v_created + v_resp * interval '1 minute', 'sla_breach', 'Нарушен срок реакции по SLA');
        END IF;
        IF (CASE WHEN v_status IN ('resolved', 'closed') THEN r_off ELSE age END) > v_resv THEN
            INSERT INTO incident_history (incident_id, event_time, event_type, details)
            VALUES (v_inc, v_created + v_resv * interval '1 minute', 'sla_breach', 'Нарушен срок устранения по SLA');
        END IF;
    END LOOP;
END
$seed$;

-- ---------------------------------------------------------------------
-- Отчёты руководителя: 45 суточных, 6 недельных, 2 месячных
-- ---------------------------------------------------------------------
DO $rep$
DECLARE
    head_id int;
    day0    timestamptz := date_trunc('day', now());
    d int;
BEGIN
    SELECT user_id INTO head_id FROM users WHERE role = 'head';
    FOR d IN 1..45 LOOP
        PERFORM sp_generate_report(head_id, 'daily', day0 - d * interval '1 day', day0 - (d - 1) * interval '1 day');
    END LOOP;
    FOR d IN 1..6 LOOP
        PERFORM sp_generate_report(head_id, 'weekly', day0 - d * interval '7 days', day0 - (d - 1) * interval '7 days');
    END LOOP;
    FOR d IN 1..2 LOOP
        PERFORM sp_generate_report(head_id, 'monthly', day0 - d * interval '30 days', day0 - (d - 1) * interval '30 days');
    END LOOP;
    UPDATE reports SET generated_at = period_end + interval '10 minutes';
END
$rep$;

SET session_replication_role = DEFAULT;

ANALYZE;

-- контрольные объёмы
SELECT 'users' AS "table", count(*) AS "rows" FROM users
UNION ALL SELECT 'monitoring_sources', count(*) FROM monitoring_sources
UNION ALL SELECT 'sla_policies', count(*) FROM sla_policies
UNION ALL SELECT 'incidents', count(*) FROM incidents
UNION ALL SELECT 'alerts', count(*) FROM alerts
UNION ALL SELECT 'incident_assignments', count(*) FROM incident_assignments
UNION ALL SELECT 'incident_history', count(*) FROM incident_history
UNION ALL SELECT 'reports', count(*) FROM reports;
