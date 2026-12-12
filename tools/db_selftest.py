#!/usr/bin/env python3
"""Самопроверка БД: создаёт базу, применяет db/*.sql и прогоняет сценарии (триггеры, права, статусы).

Запуск (нужен psycopg):
  python tools/db_selftest.py --host 127.0.0.1 --port 5432 --admin-user postgres [--admin-password ...] [--keep]
По умолчанию база `incidents_test` создаётся заново; --keep оставляет её после проверки,
--dbname incidents загружает данные в основную базу (она будет пересоздана!).
"""
import argparse
import pathlib
import sys
import time

import psycopg
from psycopg import errors
from psycopg.types.json import Jsonb

ROOT = pathlib.Path(__file__).resolve().parent.parent
results = []


def check(name, condition, detail=""):
    results.append((name, bool(condition), detail))
    print(("  PASS  " if condition else "  FAIL  ") + name + (f"   [{detail}]" if detail and not condition else ""))


def expect_error(name, fn, exc_type=psycopg.Error, contains=None):
    try:
        fn()
    except exc_type as exc:
        text = getattr(getattr(exc, "diag", None), "message_primary", None) or str(exc)
        check(name, contains is None or contains.lower() in text.lower(), f"сообщение: {text}")
    else:
        check(name, False, "ожидалась ошибка, но запрос выполнился")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5432)
    ap.add_argument("--admin-user", default="postgres")
    ap.add_argument("--admin-password", default="")
    ap.add_argument("--dbname", default="incidents_test")
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()
    base = dict(host=args.host, port=args.port, password=args.admin_password or None, autocommit=True)

    # ------------------------------------------------------------------ создание БД и применение скриптов
    print(f"== Создаю БД {args.dbname} на {args.host}:{args.port}")
    with psycopg.connect(dbname="postgres", user=args.admin_user, **base) as adm:
        adm.execute(f'DROP DATABASE IF EXISTS "{args.dbname}" WITH (FORCE)')
        adm.execute(f'CREATE DATABASE "{args.dbname}"')
    su = psycopg.connect(dbname=args.dbname, user=args.admin_user, **base)
    for path in sorted((ROOT / "db").glob("0*.sql")):
        started = time.perf_counter()
        try:
            su.execute(path.read_text(encoding="utf-8"))
        except psycopg.Error as exc:
            print(f"!! Ошибка в {path.name}: {exc}")
            sys.exit(1)
        print(f"   {path.name}: ок ({time.perf_counter() - started:.1f} с)")

    print("\n== Объём данных")
    counts = {}
    for table in ("users", "monitoring_sources", "sla_policies", "incidents", "alerts",
                  "incident_assignments", "incident_history", "reports"):
        counts[table] = su.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        print(f"   {table:<22}{counts[table]:>6}")
    big = [t for t, n in counts.items() if n >= 50]
    check("не менее 4 таблиц содержат >= 50 строк", len(big) >= 4, ", ".join(big))
    check("в таблице users 12 строк, sources 6, sla 6", (counts["users"], counts["monitoring_sources"], counts["sla_policies"]) == (12, 6, 6))

    print("\n== Согласованность сидов")
    check("активная SLA-политика ровно одна на уровень",
          su.execute("SELECT count(*) FROM (SELECT severity FROM sla_policies WHERE is_active GROUP BY severity HAVING count(*) > 1) t").fetchone()[0] == 0
          and su.execute("SELECT count(DISTINCT severity) FROM sla_policies WHERE is_active").fetchone()[0] == 4)
    check("у каждого инцидента не более одного текущего исполнителя",
          su.execute("SELECT count(*) FROM (SELECT incident_id FROM incident_assignments WHERE is_current GROUP BY 1 HAVING count(*) > 1) t").fetchone()[0] == 0)
    check("resolved_at/closed_at согласованы со статусом",
          su.execute("""SELECT count(*) FROM incidents WHERE
                        (status IN ('resolved','closed') AND resolved_at IS NULL)
                     OR (status IN ('new','assigned','in_progress') AND (resolved_at IS NOT NULL OR closed_at IS NOT NULL))
                     OR (status = 'closed' AND closed_at IS NULL)""").fetchone()[0] == 0)
    check("нет событий истории из будущего",
          su.execute("SELECT count(*) FROM incident_history WHERE event_time > now() + interval '1 minute'").fetchone()[0] == 0)
    check("хронология: взят в работу не раньше создания, устранён не раньше взятия",
          su.execute("""SELECT count(*) FROM incidents WHERE first_response_at < created_at
                        OR resolved_at < COALESCE(first_response_at, created_at)""").fetchone()[0] == 0)
    sla_row = su.execute("SELECT * FROM v_dashboard_kpi").fetchone()
    print("   KPI:", sla_row)
    check("v_dashboard_kpi возвращает показатели", sla_row is not None and sla_row[0] > 0)
    check("закрытых и открытых инцидентов в сидах достаточно для демонстрации",
          su.execute("SELECT count(*) FILTER (WHERE status='closed'), count(*) FILTER (WHERE status IN ('new','assigned','in_progress')) FROM incidents").fetchone()[0] > 20)

    # ------------------------------------------------------------------ вход и права
    print("\n== Аутентификация и права")
    app = psycopg.connect(dbname=args.dbname, user="incident_app", password="incident_app_pwd", host=args.host,
                          port=args.port, autocommit=True)
    check("fn_authenticate: верный пароль", app.execute("SELECT role FROM fn_authenticate('head','head123')").fetchone() == ("head",))
    check("fn_authenticate: неверный пароль", app.execute("SELECT * FROM fn_authenticate('head','wrong')").fetchone() is None)
    expect_error("служебная учётка без SET ROLE не читает данные", lambda: app.execute("SELECT * FROM v_incident_board LIMIT 1"),
                 errors.InsufficientPrivilege)

    uid = {r[0]: r[1] for r in su.execute("SELECT login, user_id FROM users")}
    inc_open = su.execute("SELECT incident_id FROM incidents WHERE status = 'new' ORDER BY incident_id LIMIT 1").fetchone()[0]

    app.execute("SET ROLE app_observer")
    check("наблюдатель читает v_incident_board", app.execute("SELECT count(*) FROM v_incident_board").fetchone()[0] > 100)
    expect_error("наблюдатель не читает таблицу users", lambda: app.execute("SELECT * FROM users"), errors.InsufficientPrivilege)
    expect_error("наблюдатель не читает таблицу incidents", lambda: app.execute("SELECT * FROM incidents"), errors.InsufficientPrivilege)
    expect_error("наблюдатель не назначает исполнителей",
                 lambda: app.execute("SELECT sp_assign_incident(%s,%s,%s,NULL)", (inc_open, uid["engineer"], uid["observer"])),
                 errors.InsufficientPrivilege)
    expect_error("наблюдатель не пишет в incidents", lambda: app.execute("UPDATE incidents SET status='closed'"), errors.InsufficientPrivilege)
    app.execute("RESET ROLE")

    app.execute("SET ROLE app_engineer")
    expect_error("инженер не регистрирует инциденты",
                 lambda: app.execute("SELECT sp_register_incident(%s,'x','y','h','low')", (uid["engineer"],)), errors.InsufficientPrivilege)
    expect_error("инженер не видит v_users_public", lambda: app.execute("SELECT * FROM v_users_public"), errors.InsufficientPrivilege)
    app.execute("RESET ROLE")

    # ------------------------------------------------------------------ сценарий: алерт -> инцидент
    app.execute("SET ROLE app_observer")
    check("наблюдатель читает v_sla_breaches (страница «Контроль SLA»)",
          app.execute("SELECT count(*) FROM v_sla_breaches").fetchone()[0] > 0)
    expect_error("наблюдатель не читает отчёты (v_rep_unassigned)",
                 lambda: app.execute("SELECT * FROM v_rep_unassigned"), errors.InsufficientPrivilege)
    app.execute("RESET ROLE")
    app.execute("SET ROLE app_engineer")
    expect_error("инженер не создаёт пользователей",
                 lambda: app.execute("SELECT sp_create_user(%s,'x1','secret1','Икс','x@corp.local','observer')", (uid["engineer"],)),
                 errors.InsufficientPrivilege)
    app.execute("RESET ROLE")

    print("\n== Конвейер алерта (под учётной записью сборщика)")
    col = psycopg.connect(dbname=args.dbname, user="incident_collector", password="incident_collector_pwd",
                          host=args.host, port=args.port, autocommit=True)
    now = su.execute("SELECT now()").fetchone()[0]

    def ingest(ext, host="test-host-1", name="TestHighCpu", sev="high", status="firing", fired=None, resolved=None, src=2):
        return col.execute("SELECT ingest_alert(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                           (src, ext, host, name, sev, status, f"{name} on {host}", Jsonb({"k": "v"}), fired or now, resolved)).fetchone()[0]

    a1 = ingest("t-001")
    inc = su.execute("SELECT incident_id FROM alerts WHERE alert_id=%s", (a1,)).fetchone()[0]
    row = su.execute("SELECT status, policy_id, created_by FROM incidents WHERE incident_id=%s", (inc,)).fetchone()
    check("алерт создал инцидент в статусе new", row[0] == "new" and row[2] is None)
    check("инцидент получил активную политику SLA 'high'",
          su.execute("SELECT severity FROM sla_policies WHERE policy_id=%s", (row[1],)).fetchone()[0] == "high")
    check("в истории есть запись 'created'",
          su.execute("SELECT count(*) FROM incident_history WHERE incident_id=%s AND event_type='created'", (inc,)).fetchone()[0] == 1)

    check("повторная отправка того же алерта идемпотентна", ingest("t-001") == a1
          and su.execute("SELECT count(*) FROM alerts WHERE external_id='t-001'").fetchone()[0] == 1)

    a2 = ingest("t-002", fired=now)
    inc2 = su.execute("SELECT incident_id FROM alerts WHERE alert_id=%s", (a2,)).fetchone()[0]
    check("алерт с тем же хостом и названием присоединён к открытому инциденту", inc2 == inc)
    ingest("t-003", sev="critical")
    check("более критичный алерт повысил критичность (эскалация)",
          su.execute("SELECT p.severity FROM incidents i JOIN sla_policies p USING(policy_id) WHERE i.incident_id=%s", (inc,)).fetchone()[0] == "critical"
          and su.execute("SELECT count(*) FROM incident_history WHERE incident_id=%s AND event_type='escalated'", (inc,)).fetchone()[0] == 1)

    ingest("t-other", host="test-host-2", name="OtherAlert", sev="low")
    inc_other = su.execute("SELECT incident_id FROM alerts WHERE external_id='t-other'").fetchone()[0]
    check("другой хост — отдельный инцидент", inc_other != inc)

    n = col.execute("SELECT sp_resolve_alert(2, 't-other', NULL)").fetchone()[0]
    check("восстановление алерта без работ по инциденту -> автоустранение",
          n == 1 and su.execute("SELECT status FROM incidents WHERE incident_id=%s", (inc_other,)).fetchone()[0] == "resolved"
          and su.execute("SELECT count(*) FROM incident_history WHERE incident_id=%s AND event_type='auto_resolved'", (inc_other,)).fetchone()[0] == 1)

    # sp_resolve_missing: все активные алерты источника 2, которых нет в списке
    ingest("t-keep", host="test-host-3", name="KeepAlert", sev="medium")
    ingest("t-gone", host="test-host-4", name="GoneAlert", sev="medium")
    gone_inc = su.execute("SELECT incident_id FROM alerts WHERE external_id='t-gone'").fetchone()[0]
    n = col.execute("SELECT sp_resolve_missing(2, ARRAY['t-keep','t-001','t-002','t-003']::text[])").fetchone()[0]
    check("sp_resolve_missing снимает только исчезнувшие алерты",
          n >= 1 and su.execute("SELECT status FROM alerts WHERE external_id='t-gone'").fetchone()[0] == "resolved"
          and su.execute("SELECT status FROM alerts WHERE external_id='t-keep'").fetchone()[0] == "firing"
          and su.execute("SELECT status FROM incidents WHERE incident_id=%s", (gone_inc,)).fetchone()[0] == "resolved")
    expect_error("сборщик не читает таблицу incidents", lambda: col.execute("SELECT * FROM incidents"), errors.InsufficientPrivilege)
    expect_error("сборщик не вызывает пользовательские процедуры",
                 lambda: col.execute("SELECT sp_change_status(%s,'closed',%s,'x')", (inc, uid["head"])), errors.InsufficientPrivilege)

    # ------------------------------------------------------------------ сценарий: назначение и статусы
    print("\n== Назначение и смена статусов")
    adm = psycopg.connect(dbname=args.dbname, user="incident_app", password="incident_app_pwd", host=args.host,
                          port=args.port, autocommit=True)
    adm.execute("SET ROLE app_admin")
    expect_error("нельзя назначить на роль не-инженера",
                 lambda: adm.execute("SELECT sp_assign_incident(%s,%s,%s,NULL)", (inc, uid["observer"], uid["admin"])),
                 contains="инженер")
    expect_error("пустой заголовок при регистрации",
                 lambda: adm.execute("SELECT sp_register_incident(%s,'  ','d','h','low')", (uid["admin"],)), contains="Заголовок")
    manual = adm.execute("SELECT sp_register_incident(%s,%s,%s,%s,%s)",
                         (uid["admin"], "Не работает принтер", "Принтер на 2 этаже", "print-02", "low")).fetchone()[0]
    check("ручная регистрация инцидента",
          su.execute("SELECT status, created_by FROM incidents WHERE incident_id=%s", (manual,)).fetchone() == ("new", uid["admin"]))

    adm.execute("SELECT sp_assign_incident(%s,%s,%s,%s)", (inc, uid["engineer"], uid["admin"], "срочно"))
    check("назначение перевело инцидент в 'assigned'",
          su.execute("SELECT status FROM incidents WHERE incident_id=%s", (inc,)).fetchone()[0] == "assigned"
          and su.execute("SELECT engineer_id FROM incident_assignments WHERE incident_id=%s AND is_current", (inc,)).fetchone()[0] == uid["engineer"])
    adm.execute("SELECT sp_assign_incident(%s,%s,%s,NULL)", (inc, uid["smirnov"], uid["admin"]))
    check("переназначение: прежнее назначение снято, текущее одно",
          su.execute("SELECT count(*) FILTER (WHERE is_current), count(*) FROM incident_assignments WHERE incident_id=%s", (inc,)).fetchone() == (1, 2))
    adm.execute("SELECT sp_assign_incident(%s,%s,%s,NULL)", (inc, uid["engineer"], uid["admin"]))
    adm.execute("RESET ROLE")

    eng = psycopg.connect(dbname=args.dbname, user="incident_app", password="incident_app_pwd", host=args.host,
                          port=args.port, autocommit=True)
    eng.execute("SET ROLE app_engineer")
    expect_error("инженер не может менять чужой инцидент",
                 lambda: eng.execute("SELECT sp_change_status(%s,'in_progress',%s,NULL)", (inc, uid["smirnov"])),
                 contains="только назначенных")
    expect_error("недопустимый переход assigned -> resolved",
                 lambda: eng.execute("SELECT sp_change_status(%s,'resolved',%s,'x')", (inc, uid["engineer"])), contains="недопустим")
    eng.execute("SELECT sp_change_status(%s,'in_progress',%s,NULL)", (inc, uid["engineer"]))
    check("инженер взял инцидент в работу (first_response_at проставлен)",
          su.execute("SELECT status, first_response_at IS NOT NULL FROM incidents WHERE incident_id=%s", (inc,)).fetchone() == ("in_progress", True))
    expect_error("для 'resolved' обязателен комментарий",
                 lambda: eng.execute("SELECT sp_change_status(%s,'resolved',%s,'')", (inc, uid["engineer"])), contains="Опишите")
    eng.execute("SELECT sp_add_comment(%s,%s,%s)", (inc, uid["engineer"], "Причина — утечка памяти, перезапускаю сервис"))
    eng.execute("SELECT sp_change_status(%s,'resolved',%s,%s)", (inc, uid["engineer"], "Перезапущен сервис"))
    check("устранение: статус, resolved_at и resolution",
          su.execute("SELECT status, resolved_at IS NOT NULL, resolution FROM incidents WHERE incident_id=%s", (inc,)).fetchone()
          == ("resolved", True, "Перезапущен сервис"))
    expect_error("инженер не закрывает инциденты",
                 lambda: eng.execute("SELECT sp_change_status(%s,'closed',%s,'x')", (inc, uid["engineer"])), contains="Закрывать")
    eng.execute("RESET ROLE")

    adm.execute("SET ROLE app_admin")
    adm.execute("SELECT sp_change_status(%s,'closed',%s,'ок')", (inc, uid["admin"]))
    adm.execute("RESET ROLE")
    check("администратор закрыл инцидент (closed_at проставлен)",
          su.execute("SELECT status, closed_at IS NOT NULL FROM incidents WHERE incident_id=%s", (inc,)).fetchone() == ("closed", True))
    hist = [r[0] for r in su.execute("SELECT event_type FROM incident_history WHERE incident_id=%s ORDER BY history_id", (inc,))]
    print("   история инцидента:", hist)
    check("журнал содержит всю цепочку событий",
          {"created", "alert_attached", "escalated", "assigned", "status_changed", "comment"} <= set(hist))
    ingest("t-004")
    check("после закрытия новый такой же алерт создаёт новый инцидент",
          su.execute("SELECT incident_id FROM alerts WHERE external_id='t-004'").fetchone()[0] != inc)

    # ------------------------------------------------------------------ аудит и руководитель
    print("\n== Аудит и функции руководителя")
    expect_error("журнал: UPDATE запрещён даже владельцу", lambda: su.execute("UPDATE incident_history SET details='x'"),
                 contains="неизменяем")
    expect_error("журнал: DELETE запрещён даже владельцу", lambda: su.execute("DELETE FROM incident_history"),
                 contains="неизменяем")

    head = psycopg.connect(dbname=args.dbname, user="incident_app", password="incident_app_pwd", host=args.host,
                           port=args.port, autocommit=True)
    head.execute("SET ROLE app_head")
    rid = head.execute("SELECT sp_generate_report(%s,'custom', now() - interval '3 days', now(), NULL)", (uid["head"],)).fetchone()[0]
    rep = su.execute("SELECT total_incidents, resolved_incidents, details FROM reports WHERE report_id=%s", (rid,)).fetchone()
    check("отчёт сформирован", rep[0] > 0 and "by_severity" in rep[2], str(rep))
    pol = head.execute("SELECT sp_approve_sla(%s,'medium',30,600,'SLA: средний v3','ужесточён')", (uid["head"],)).fetchone()[0]
    check("новая версия SLA активна, прежняя деактивирована (в базе осталась)",
          su.execute("SELECT count(*) FILTER (WHERE is_active), count(*) FROM sla_policies WHERE severity='medium'").fetchone() == (1, 2)
          and su.execute("SELECT is_active FROM sla_policies WHERE policy_id=%s", (pol,)).fetchone()[0])
    new_id = head.execute("SELECT sp_create_user(%s,'newuser','secret1','Новый Сотрудник','new@corp.local','engineer')", (uid["head"],)).fetchone()[0]
    check("руководитель создал пользователя; пароль хранится хэшем",
          su.execute("SELECT password_hash LIKE '$2%%' FROM users WHERE user_id=%s", (new_id,)).fetchone()[0])
    expect_error("нельзя заблокировать самого себя",
                 lambda: head.execute("SELECT sp_set_user_active(%s,%s,false)", (uid["head"], uid["head"])), contains="самого себя")
    expect_error("руководитель не читает хэши паролей",
                 lambda: head.execute("SELECT password_hash FROM users"), errors.InsufficientPrivilege)
    check("руководитель читает таблицы для SQL-консоли", head.execute("SELECT count(*) FROM incidents").fetchone()[0] > 100)
    expect_error("руководитель не может изменять таблицы напрямую",
                 lambda: head.execute("UPDATE incidents SET status='closed'"), errors.InsufficientPrivilege)
    head.execute("RESET ROLE")

    sla_n = col.execute("SELECT sp_check_sla()").fetchone()[0]
    check("sp_check_sla отрабатывает и не дублирует нарушения", col.execute("SELECT sp_check_sla()").fetchone()[0] == 0, f"первый вызов зафиксировал {sla_n}")

    # ------------------------------------------------------------------ администратор ведёт справочники и отчёты
    print("\n== Администратор: пользователи, источники, отчёты (раздел 3.2 курсовой)")
    adm.execute("SET ROLE app_admin")
    new_eng = adm.execute("SELECT sp_create_user(%s,'adm_user','secret1','Инженер от администратора','adm@corp.local','engineer')",
                          (uid["admin"],)).fetchone()[0]
    check("администратор создал инженера", su.execute("SELECT role FROM users WHERE user_id=%s", (new_eng,)).fetchone()[0] == "engineer")
    expect_error("администратор не создаёт руководителя",
                 lambda: adm.execute("SELECT sp_create_user(%s,'adm_boss','secret1','Босс','b@corp.local','head')", (uid["admin"],)),
                 contains="только инженеров")
    expect_error("администратор не блокирует руководителя",
                 lambda: adm.execute("SELECT sp_set_user_active(%s,%s,false)", (uid["admin"], uid["head"])), contains="не может изменять")
    adm.execute("SELECT sp_set_user_active(%s,%s,false)", (uid["admin"], new_eng))
    check("администратор заблокировал инженера",
          not su.execute("SELECT is_active FROM users WHERE user_id=%s", (new_eng,)).fetchone()[0])
    src_id = su.execute("SELECT source_id FROM monitoring_sources ORDER BY source_id LIMIT 1").fetchone()[0]
    adm.execute("SELECT sp_set_source_enabled(%s,%s,false)", (uid["admin"], src_id))
    check("администратор отключил источник",
          not su.execute("SELECT is_enabled FROM monitoring_sources WHERE source_id=%s", (src_id,)).fetchone()[0])
    adm.execute("SELECT sp_set_source_enabled(%s,%s,true)", (uid["admin"], src_id))
    rid2 = adm.execute("SELECT sp_generate_report(%s,'custom', now() - interval '2 days', now(), NULL)", (uid["admin"],)).fetchone()[0]
    check("администратор сформировал отчёт",
          su.execute("SELECT generated_by FROM reports WHERE report_id=%s", (rid2,)).fetchone()[0] == uid["admin"])
    expect_error("администратор не утверждает нормативы SLA",
                 lambda: adm.execute("SELECT sp_approve_sla(%s,'low',60,600,NULL,NULL)", (uid["admin"],)), errors.InsufficientPrivilege)

    # четыре выборки из курсовой (раздел 1) — представления для страниц «Контроль SLA» и «Отчёты»
    by_src = adm.execute("SELECT count(DISTINCT source_id), count(*) FROM v_rep_incidents_by_source").fetchone()
    check("отчёт 1: инциденты по источникам (есть оба типа источников и много строк)", by_src[0] >= 2 and by_src[1] > 50, str(by_src))
    br = adm.execute("SELECT count(*), bool_and(COALESCE(resolve_overdue_min, response_overdue_min) > 0) FROM v_sla_breaches").fetchone()
    check("отчёт 2: нарушения SLA — просрочка в минутах положительная", br[0] > 0 and br[1], str(br))
    ld = adm.execute("SELECT count(*), sum(open_incidents) FROM v_engineer_load").fetchone()
    check("отчёт 3: загруженность исполнителей", ld[0] >= 4 and ld[1] > 0, str(ld))
    ua = adm.execute("SELECT count(*), bool_and(status = 'new'), min(waiting_min) FROM v_rep_unassigned").fetchone()
    check("отчёт 4: неназначенные — только «new», время ожидания считается", ua[1] is not False and (ua[0] == 0 or ua[2] >= 0), str(ua))
    adm.execute("RESET ROLE")

    # ------------------------------------------------------------------ итог
    failed = [r for r in results if not r[1]]
    print(f"\n== Итог: {len(results) - len(failed)} из {len(results)} проверок пройдено")
    for name, _, detail in failed:
        print("   НЕ ПРОЙДЕНО:", name, detail)
    for conn in (app, col, adm, eng, head, su):
        conn.close()
    if not args.keep:
        with psycopg.connect(dbname="postgres", user=args.admin_user, **base) as a2:
            a2.execute(f'DROP DATABASE IF EXISTS "{args.dbname}" WITH (FORCE)')
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
