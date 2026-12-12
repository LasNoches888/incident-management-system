# База данных `incidents` — обзор

Сформировано: 28.11.2026 18:37. PostgreSQL 16, база `incidents` на 192.168.111.131:5432.

## Таблицы

| Таблица | Строк | Назначение |
|---|---:|---|
| `alerts` | 815 | алерты, пришедшие из мониторинга |
| `incident_assignments` | 150 | назначения исполнителей (история) |
| `incident_history` | 2235 | журнал событий инцидента (неизменяемый) |
| `incidents` | 757 | инциденты: статус, критичность, сроки |
| `monitoring_sources` | 6 | источники алертов (Zabbix / Prometheus) |
| `reports` | 54 | сформированные отчёты за период |
| `sla_policies` | 6 | нормативы SLA, версионируются |
| `users` | 12 | пользователи и роли доступа |

## Колонки таблиц

### `alerts`

| Колонка | Тип | NULL | По умолчанию |
|---|---|---|---|
| `alert_id` | bigint | NO | nextval('alerts_alert_id_seq'::regclass) |
| `source_id` | integer | NO |  |
| `external_id` | character varying | NO |  |
| `host` | character varying | NO |  |
| `alert_name` | character varying | NO |  |
| `severity` | character varying | NO |  |
| `status` | character varying | NO | 'firing'::character varying |
| `message` | text | YES |  |
| `labels` | jsonb | NO | '{}'::jsonb |
| `fired_at` | timestamp with time zone | NO |  |
| `resolved_at` | timestamp with time zone | YES |  |
| `received_at` | timestamp with time zone | NO | now() |
| `incident_id` | integer | YES |  |

### `incident_assignments`

| Колонка | Тип | NULL | По умолчанию |
|---|---|---|---|
| `assignment_id` | integer | NO | nextval('incident_assignments_assignment_id_seq'::regclass) |
| `incident_id` | integer | NO |  |
| `engineer_id` | integer | NO |  |
| `assigned_by` | integer | NO |  |
| `assigned_at` | timestamp with time zone | NO | now() |
| `released_at` | timestamp with time zone | YES |  |
| `is_current` | boolean | NO | true |
| `comment` | text | YES |  |

### `incident_history`

| Колонка | Тип | NULL | По умолчанию |
|---|---|---|---|
| `history_id` | bigint | NO | nextval('incident_history_history_id_seq'::regclass) |
| `incident_id` | integer | NO |  |
| `user_id` | integer | YES |  |
| `event_time` | timestamp with time zone | NO | now() |
| `event_type` | character varying | NO |  |
| `old_status` | character varying | YES |  |
| `new_status` | character varying | YES |  |
| `details` | text | YES |  |

### `incidents`

| Колонка | Тип | NULL | По умолчанию |
|---|---|---|---|
| `incident_id` | integer | NO | nextval('incidents_incident_id_seq'::regclass) |
| `title` | character varying | NO |  |
| `description` | text | YES |  |
| `host` | character varying | NO |  |
| `status` | character varying | NO | 'new'::character varying |
| `policy_id` | integer | NO |  |
| `created_by` | integer | YES |  |
| `created_at` | timestamp with time zone | NO | now() |
| `first_response_at` | timestamp with time zone | YES |  |
| `resolved_at` | timestamp with time zone | YES |  |
| `closed_at` | timestamp with time zone | YES |  |
| `resolution` | text | YES |  |

### `monitoring_sources`

| Колонка | Тип | NULL | По умолчанию |
|---|---|---|---|
| `source_id` | integer | NO | nextval('monitoring_sources_source_id_seq'::regclass) |
| `name` | character varying | NO |  |
| `source_type` | character varying | NO |  |
| `base_url` | character varying | NO |  |
| `poll_interval_sec` | integer | NO | 30 |
| `is_enabled` | boolean | NO | true |
| `last_poll_at` | timestamp with time zone | YES |  |
| `last_poll_status` | character varying | YES |  |
| `created_at` | timestamp with time zone | NO | now() |

### `reports`

| Колонка | Тип | NULL | По умолчанию |
|---|---|---|---|
| `report_id` | integer | NO | nextval('reports_report_id_seq'::regclass) |
| `title` | character varying | NO |  |
| `report_type` | character varying | NO |  |
| `period_start` | timestamp with time zone | NO |  |
| `period_end` | timestamp with time zone | NO |  |
| `generated_by` | integer | NO |  |
| `generated_at` | timestamp with time zone | NO | now() |
| `total_incidents` | integer | NO |  |
| `resolved_incidents` | integer | NO |  |
| `breached_incidents` | integer | NO |  |
| `avg_resolve_min` | numeric | YES |  |
| `details` | jsonb | NO | '{}'::jsonb |

### `sla_policies`

| Колонка | Тип | NULL | По умолчанию |
|---|---|---|---|
| `policy_id` | integer | NO | nextval('sla_policies_policy_id_seq'::regclass) |
| `name` | character varying | NO |  |
| `severity` | character varying | NO |  |
| `response_minutes` | integer | NO |  |
| `resolve_minutes` | integer | NO |  |
| `description` | text | YES |  |
| `approved_by` | integer | NO |  |
| `approved_at` | timestamp with time zone | NO | now() |
| `is_active` | boolean | NO | true |

### `users`

| Колонка | Тип | NULL | По умолчанию |
|---|---|---|---|
| `user_id` | integer | NO | nextval('users_user_id_seq'::regclass) |
| `login` | character varying | NO |  |
| `password_hash` | text | NO |  |
| `full_name` | character varying | NO |  |
| `email` | character varying | NO |  |
| `role` | character varying | NO |  |
| `is_active` | boolean | NO | true |
| `created_at` | timestamp with time zone | NO | now() |

## Ограничения и индексы

### `alerts`

- `alerts_incident_id_fkey`: FOREIGN KEY (incident_id) REFERENCES incidents(incident_id)
- `alerts_pkey`: PRIMARY KEY (alert_id)
- `alerts_severity_check`: CHECK (((severity)::text = ANY ((ARRAY['low'::character varying, 'medium'::character varying, 'high'::character varying, 'critical'::character varying])::text[])))
- `alerts_source_id_fkey`: FOREIGN KEY (source_id) REFERENCES monitoring_sources(source_id)
- `alerts_status_check`: CHECK (((status)::text = ANY ((ARRAY['firing'::character varying, 'resolved'::character varying])::text[])))
- `uq_alert_event`: UNIQUE (source_id, external_id, fired_at)
- индекс `alerts_pkey`: `CREATE UNIQUE INDEX alerts_pkey ON public.alerts USING btree (alert_id)`
- индекс `ix_alerts_fired`: `CREATE INDEX ix_alerts_fired ON public.alerts USING btree (fired_at DESC)`
- индекс `ix_alerts_host`: `CREATE INDEX ix_alerts_host ON public.alerts USING btree (host, alert_name)`
- индекс `ix_alerts_incident`: `CREATE INDEX ix_alerts_incident ON public.alerts USING btree (incident_id)`
- индекс `ix_alerts_status`: `CREATE INDEX ix_alerts_status ON public.alerts USING btree (status)`
- индекс `uq_alert_event`: `CREATE UNIQUE INDEX uq_alert_event ON public.alerts USING btree (source_id, external_id, fired_at)`

### `incident_assignments`

- `incident_assignments_assigned_by_fkey`: FOREIGN KEY (assigned_by) REFERENCES users(user_id)
- `incident_assignments_engineer_id_fkey`: FOREIGN KEY (engineer_id) REFERENCES users(user_id)
- `incident_assignments_incident_id_fkey`: FOREIGN KEY (incident_id) REFERENCES incidents(incident_id)
- `incident_assignments_pkey`: PRIMARY KEY (assignment_id)
- индекс `incident_assignments_pkey`: `CREATE UNIQUE INDEX incident_assignments_pkey ON public.incident_assignments USING btree (assignment_id)`
- индекс `ix_assignment_engineer`: `CREATE INDEX ix_assignment_engineer ON public.incident_assignments USING btree (engineer_id)`
- индекс `ux_assignment_current`: `CREATE UNIQUE INDEX ux_assignment_current ON public.incident_assignments USING btree (incident_id) WHERE is_current`

### `incident_history`

- `incident_history_event_type_check`: CHECK (((event_type)::text = ANY ((ARRAY['created'::character varying, 'alert_attached'::character varying, 'assigned'::character varying, 'status_changed'::character varying, 'comment'::character varying, 'escalated'::character varying, 'auto_resolved'::character varying, 'sla_breach'::character varying])::text[])))
- `incident_history_incident_id_fkey`: FOREIGN KEY (incident_id) REFERENCES incidents(incident_id)
- `incident_history_pkey`: PRIMARY KEY (history_id)
- `incident_history_user_id_fkey`: FOREIGN KEY (user_id) REFERENCES users(user_id)
- индекс `incident_history_pkey`: `CREATE UNIQUE INDEX incident_history_pkey ON public.incident_history USING btree (history_id)`
- индекс `ix_history_incident`: `CREATE INDEX ix_history_incident ON public.incident_history USING btree (incident_id, event_time)`

### `incidents`

- `incidents_created_by_fkey`: FOREIGN KEY (created_by) REFERENCES users(user_id)
- `incidents_pkey`: PRIMARY KEY (incident_id)
- `incidents_policy_id_fkey`: FOREIGN KEY (policy_id) REFERENCES sla_policies(policy_id)
- `incidents_status_check`: CHECK (((status)::text = ANY ((ARRAY['new'::character varying, 'assigned'::character varying, 'in_progress'::character varying, 'resolved'::character varying, 'closed'::character varying])::text[])))
- индекс `incidents_pkey`: `CREATE UNIQUE INDEX incidents_pkey ON public.incidents USING btree (incident_id)`
- индекс `ix_incidents_created`: `CREATE INDEX ix_incidents_created ON public.incidents USING btree (created_at DESC)`
- индекс `ix_incidents_host`: `CREATE INDEX ix_incidents_host ON public.incidents USING btree (host)`
- индекс `ix_incidents_status`: `CREATE INDEX ix_incidents_status ON public.incidents USING btree (status)`

### `monitoring_sources`

- `monitoring_sources_name_key`: UNIQUE (name)
- `monitoring_sources_pkey`: PRIMARY KEY (source_id)
- `monitoring_sources_poll_interval_sec_check`: CHECK (((poll_interval_sec >= 5) AND (poll_interval_sec <= 3600)))
- `monitoring_sources_source_type_check`: CHECK (((source_type)::text = ANY ((ARRAY['zabbix'::character varying, 'prometheus'::character varying])::text[])))
- индекс `monitoring_sources_name_key`: `CREATE UNIQUE INDEX monitoring_sources_name_key ON public.monitoring_sources USING btree (name)`
- индекс `monitoring_sources_pkey`: `CREATE UNIQUE INDEX monitoring_sources_pkey ON public.monitoring_sources USING btree (source_id)`

### `reports`

- `reports_check`: CHECK ((period_end > period_start))
- `reports_generated_by_fkey`: FOREIGN KEY (generated_by) REFERENCES users(user_id)
- `reports_pkey`: PRIMARY KEY (report_id)
- `reports_report_type_check`: CHECK (((report_type)::text = ANY ((ARRAY['daily'::character varying, 'weekly'::character varying, 'monthly'::character varying, 'custom'::character varying])::text[])))
- индекс `ix_reports_period`: `CREATE INDEX ix_reports_period ON public.reports USING btree (period_start DESC)`
- индекс `reports_pkey`: `CREATE UNIQUE INDEX reports_pkey ON public.reports USING btree (report_id)`

### `sla_policies`

- `sla_policies_approved_by_fkey`: FOREIGN KEY (approved_by) REFERENCES users(user_id)
- `sla_policies_check`: CHECK ((resolve_minutes >= response_minutes))
- `sla_policies_pkey`: PRIMARY KEY (policy_id)
- `sla_policies_response_minutes_check`: CHECK ((response_minutes > 0))
- `sla_policies_severity_check`: CHECK (((severity)::text = ANY ((ARRAY['low'::character varying, 'medium'::character varying, 'high'::character varying, 'critical'::character varying])::text[])))
- индекс `sla_policies_pkey`: `CREATE UNIQUE INDEX sla_policies_pkey ON public.sla_policies USING btree (policy_id)`
- индекс `ux_sla_active_per_severity`: `CREATE UNIQUE INDEX ux_sla_active_per_severity ON public.sla_policies USING btree (severity) WHERE is_active`

### `users`

- `users_email_key`: UNIQUE (email)
- `users_login_key`: UNIQUE (login)
- `users_pkey`: PRIMARY KEY (user_id)
- `users_role_check`: CHECK (((role)::text = ANY ((ARRAY['head'::character varying, 'admin'::character varying, 'engineer'::character varying, 'observer'::character varying])::text[])))
- индекс `users_email_key`: `CREATE UNIQUE INDEX users_email_key ON public.users USING btree (email)`
- индекс `users_login_key`: `CREATE UNIQUE INDEX users_login_key ON public.users USING btree (login)`
- индекс `users_pkey`: `CREATE UNIQUE INDEX users_pkey ON public.users USING btree (user_id)`

## Представления

| Представление | Назначение |
|---|---|
| `v_alerts_feed` | лента алертов с источником |
| `v_alerts_hourly` | алерты по часам за сутки |
| `v_assignments` | назначения с ФИО |
| `v_dashboard_kpi` | показатели дашборда |
| `v_engineer_load` | нагрузка инженеров |
| `v_incident_board` | доска инцидентов с дедлайнами и признаками просрочки |
| `v_incident_history` | журнал с ФИО автора |
| `v_rep_incidents_by_source` | отчёт: инциденты по источнику |
| `v_rep_unassigned` | отчёт: неназначенные инциденты |
| `v_reports` | отчёты с ФИО сформировавшего |
| `v_sla_breaches` | просроченные инциденты и минуты просрочки |
| `v_sla_policies_all` | все версии нормативов SLA |
| `v_sla_summary` | выполнение SLA за 30 суток |
| `v_sources` | источники с объёмами алертов |
| `v_users_public` | пользователи без хэшей паролей |

## Функции и процедуры

| Функция | Аргументы | Возвращает | Тип |
|---|---|---|---|
| `armor` | bytea | text | функция |
| `armor` | bytea, text[], text[] | text | функция |
| `crypt` | text, text | text | функция |
| `dearmor` | text | bytea | функция |
| `decrypt` | bytea, bytea, text | bytea | функция |
| `decrypt_iv` | bytea, bytea, bytea, text | bytea | функция |
| `digest` | bytea, text | bytea | функция |
| `digest` | text, text | bytea | функция |
| `encrypt` | bytea, bytea, text | bytea | функция |
| `encrypt_iv` | bytea, bytea, bytea, text | bytea | функция |
| `fn_authenticate` | p_login text, p_password text | TABLE(user_id integer, full_name text, role text) | функция |
| `fn_firing_external_ids` | p_source_id integer | TABLE(external_id text, fired_at timestamp with time zone) | функция |
| `fn_log` | p_incident integer, p_user integer, p_type text, p_old text, p_new text, p_details text | void | функция |
| `fn_policy_for` | p_severity text | integer | функция |
| `fn_require_role` | p_user_id integer, p_roles text[] | void | функция |
| `fn_severity_rank` | p_sev text | integer | функция |
| `fn_user_role` | p_user_id integer | text | функция |
| `gen_random_bytes` | integer | bytea | функция |
| `gen_random_uuid` | — | uuid | функция |
| `gen_salt` | text | text | функция |
| `gen_salt` | text, integer | text | функция |
| `hmac` | text, text, text | bytea | функция |
| `hmac` | bytea, bytea, text | bytea | функция |
| `ingest_alert` | p_source_id integer, p_external_id text, p_host text, p_name text, p_severity text, p_status text, p_message text, p_labels jsonb, p_fired_at timestamp with time zone, p_resolved_at timestamp with time zone | bigint | функция |
| `pgp_armor_headers` | text, OUT key text, OUT value text | SETOF record | функция |
| `pgp_key_id` | bytea | text | функция |
| `pgp_pub_decrypt` | bytea, bytea, text, text | text | функция |
| `pgp_pub_decrypt` | bytea, bytea | text | функция |
| `pgp_pub_decrypt` | bytea, bytea, text | text | функция |
| `pgp_pub_decrypt_bytea` | bytea, bytea, text, text | bytea | функция |
| `pgp_pub_decrypt_bytea` | bytea, bytea | bytea | функция |
| `pgp_pub_decrypt_bytea` | bytea, bytea, text | bytea | функция |
| `pgp_pub_encrypt` | text, bytea, text | bytea | функция |
| `pgp_pub_encrypt` | text, bytea | bytea | функция |
| `pgp_pub_encrypt_bytea` | bytea, bytea, text | bytea | функция |
| `pgp_pub_encrypt_bytea` | bytea, bytea | bytea | функция |
| `pgp_sym_decrypt` | bytea, text, text | text | функция |
| `pgp_sym_decrypt` | bytea, text | text | функция |
| `pgp_sym_decrypt_bytea` | bytea, text | bytea | функция |
| `pgp_sym_decrypt_bytea` | bytea, text, text | bytea | функция |
| `pgp_sym_encrypt` | text, text, text | bytea | функция |
| `pgp_sym_encrypt` | text, text | bytea | функция |
| `pgp_sym_encrypt_bytea` | bytea, text, text | bytea | функция |
| `pgp_sym_encrypt_bytea` | bytea, text | bytea | функция |
| `sp_add_comment` | p_incident_id integer, p_user_id integer, p_text text | void | функция |
| `sp_approve_sla` | p_user_id integer, p_severity text, p_response_min integer, p_resolve_min integer, p_name text, p_description text | integer | функция |
| `sp_assign_incident` | p_incident_id integer, p_engineer_id integer, p_user_id integer, p_comment text | integer | функция |
| `sp_change_status` | p_incident_id integer, p_new_status text, p_user_id integer, p_comment text | void | функция |
| `sp_check_sla` | — | integer | функция |
| `sp_create_user` | p_actor integer, p_login text, p_password text, p_full_name text, p_email text, p_role text | integer | функция |
| `sp_generate_report` | p_user_id integer, p_type text, p_from timestamp with time zone, p_to timestamp with time zone, p_title text | integer | функция |
| `sp_register_incident` | p_user_id integer, p_title text, p_description text, p_host text, p_severity text | integer | функция |
| `sp_resolve_alert` | p_source_id integer, p_external_id text, p_resolved_at timestamp with time zone | integer | функция |
| `sp_resolve_missing` | p_source_id integer, p_active_ids text[] | integer | функция |
| `sp_set_source_enabled` | p_actor integer, p_source_id integer, p_enabled boolean | void | функция |
| `sp_set_user_active` | p_actor integer, p_user_id integer, p_active boolean | void | функция |
| `sp_touch_source` | p_source_id integer, p_status text | void | функция |
| `trg_alert_au` | — | trigger | функция |
| `trg_alert_bi` | — | trigger | функция |
| `trg_assignment_ai` | — | trigger | функция |
| `trg_assignment_bi` | — | trigger | функция |
| `trg_history_immutable` | — | trigger | функция |
| `trg_incident_au` | — | trigger | функция |
| `trg_incident_bu` | — | trigger | функция |

## Триггеры

| Триггер | Таблица | Момент | Событие |
|---|---|---|---|
| `trg_alert_after_update` | `alerts` | AFTER | UPDATE |
| `trg_alert_before_insert` | `alerts` | BEFORE | INSERT |
| `trg_assignment_after_insert` | `incident_assignments` | AFTER | INSERT |
| `trg_assignment_before_insert` | `incident_assignments` | BEFORE | INSERT |
| `trg_history_no_change` | `incident_history` | BEFORE | UPDATE DELETE |
| `trg_incident_after_update` | `incidents` | AFTER | UPDATE |
| `trg_incident_before_update` | `incidents` | BEFORE | UPDATE |

## Роли и права

| Роль | Вход | Описание |
|---|---|---|
| `app_admin` | нет | + регистрация, назначение, справочники, отчёты |
| `app_engineer` | нет | + смена статуса и комментарии |
| `app_head` | нет | + утверждение SLA, чтение таблиц, SQL-консоль |
| `app_observer` | нет | чтение представлений |
| `incident_app` | да | служебный вход приложения, NOINHERIT, затем SET ROLE |
| `incident_collector` | да | сборщик: только приём алертов |

## Проверочные запросы

```sql
-- сколько чего
SELECT 'incidents' AS t, count(*) FROM incidents
UNION ALL SELECT 'alerts', count(*) FROM alerts
UNION ALL SELECT 'history', count(*) FROM incident_history;

-- показатели дашборда
SELECT * FROM v_dashboard_kpi;

-- открытые инциденты с просрочкой
SELECT incident_id, severity, status, engineer, resolve_deadline, sla_state
  FROM v_incident_board WHERE sla_state = 'breached' ORDER BY resolve_deadline;

-- как отработали SLA по критичностям
SELECT severity, total_incidents, breached, compliance_pct FROM v_sla_summary;

-- последние события журнала
SELECT event_time, incident_id, event_type, author, details
  FROM v_incident_history ORDER BY event_time DESC LIMIT 20;
```

