"""Read-only executive projections and separately authorized display settings."""
from __future__ import annotations

import copy
import io
import json
import math
import re
from collections import Counter
from datetime import date, datetime, timedelta
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

from sqlalchemy import Column, DDL, Integer, MetaData, String, Table, Text, cast, event, func, insert, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError

from workspace import Conflict, Forbidden, STATUSES, WorkspaceError, ZONE, dumps, now_iso, uid, workspaces
from task_schedule import is_overdue

PAGE = "الشاشة التنفيذية"
SECTIONS = {"projects": "تقدم المشاريع", "statuses": "حالة المهام", "weekly": "إنجاز آخر سبعة أيام",
            "updates": "المستجدات القيادية", "metrics": "المؤشرات الإضافية", "upcoming": "المهام القادمة"}
metadata = MetaData()
settings = Table("gday_executive_settings", metadata, Column("id", String(20), primary_key=True),
                 Column("payload", Text, nullable=False), Column("revision", Integer, nullable=False))
# Only the owning server connection uses this table. Do not expose the new
# curation settings through any independently configured browser Data API.
event.listen(settings, "after_create", DDL("ALTER TABLE gday_executive_settings ENABLE ROW LEVEL SECURITY").execute_if(dialect="postgresql"))


def defaults():
    return {"title": "المرصد التنفيذي", "subtitle": "تقدم المشاريع والأولويات في شاشة واحدة",
            "projectIds": [], "sections": ["projects", "statuses", "weekly", "updates", "metrics"],
            "showTaskTitles": False, "updates": "", "metrics": [], "rotationSeconds": 30,
            "powerbiUrl": "", "updatedAt": ""}


def secure_powerbi_url(value):
    value = str(value or "").strip()
    if not value:
        return ""
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or parsed.netloc != "app.powerbi.com" or parsed.path != "/reportEmbed"
            or parsed.fragment or parsed.username or parsed.password):
        raise WorkspaceError("أضف رابط Power BI الآمن من Website or portal بصيغة app.powerbi.com/reportEmbed. روابط Publish to web العامة غير مقبولة.")
    query = parse_qs(parsed.query, keep_blank_values=True)
    allowed = {"reportId", "groupId", "ctid", "autoAuth", "pageName", "filterPaneEnabled", "navContentPaneEnabled"}
    if set(query) - allowed or any(len(values) != 1 for values in query.values()):
        raise WorkspaceError("رابط Power BI يتضمن إعدادات غير مدعومة؛ انسخ رابط Website or portal الأصلي.")
    guid = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
    for key in ("reportId", "groupId", "ctid"):
        if key in query and not re.fullmatch(guid, query[key][0]):
            raise WorkspaceError("معرّف تقرير Power BI غير صالح.")
    if "reportId" not in query:
        raise WorkspaceError("لم أجد reportId في رابط Power BI.")
    if "pageName" in query and not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", query["pageName"][0]):
        raise WorkspaceError("اسم صفحة Power BI غير صالح.")
    query.update(autoAuth=["true"], filterPaneEnabled=["false"], navContentPaneEnabled=["false"])
    return urlunsplit(("https", "app.powerbi.com", "/reportEmbed", urlencode({k: v[0] for k, v in query.items()}), ""))


def text(value, maximum):
    if not isinstance(value, str) or len(value) > maximum:
        raise WorkspaceError(f"النص المطلوب يتجاوز {maximum} حرفًا أو غير صالح.")
    return value.strip()


def validate_config(raw, project_ids, previous=None):
    if not isinstance(raw, dict):
        raise WorkspaceError("إعدادات الشاشة غير صالحة.")
    config = defaults()
    config["title"] = text(raw.get("title", config["title"]), 100)
    config["subtitle"] = text(raw.get("subtitle", config["subtitle"]), 200)
    if not config["title"]:
        raise WorkspaceError("اكتب عنوان الشاشة.")
    selected = raw.get("projectIds", [])
    if (not isinstance(selected, list) or any(not isinstance(p, str) for p in selected)
            or len(selected) != len(set(selected)) or not set(selected).issubset(project_ids)):
        raise WorkspaceError("أحد المشاريع المختارة لم يعد موجودًا؛ حدّث الصفحة.")
    config["projectIds"] = selected
    sections = raw.get("sections", config["sections"])
    if not isinstance(sections, list) or any(not isinstance(s, str) or s not in SECTIONS for s in sections) or len(sections) != len(set(sections)):
        raise WorkspaceError("اختر أقسام عرض صحيحة.")
    config["sections"] = sections
    config["showTaskTitles"] = raw.get("showTaskTitles", False) is True
    config["updates"] = text(raw.get("updates", ""), 5000)
    rotation = raw.get("rotationSeconds", 30)
    if type(rotation) is not int or not 15 <= rotation <= 120:
        raise WorkspaceError("مدة تبديل شاشة العرض من 15 إلى 120 ثانية.")
    config["rotationSeconds"] = rotation
    config["powerbiUrl"] = secure_powerbi_url(raw.get("powerbiUrl", ""))
    metrics = raw.get("metrics", [])
    if not isinstance(metrics, list) or len(metrics) > 24:
        raise WorkspaceError("يمكن إضافة 24 مؤشرًا إلى الشاشة.")
    old = {m["id"]: m for m in (previous or {}).get("metrics", [])}
    seen = set()
    for item in metrics:
        if not isinstance(item, dict):
            raise WorkspaceError("بيانات المؤشر غير صالحة.")
        ident = item.get("id") or uid("kpi_")
        if not isinstance(ident, str) or len(ident) > 80 or ident in seen:
            raise WorkspaceError("معرّف مؤشر غير صالح أو مكرر.")
        seen.add(ident)
        metric = {"id": ident, "label": text(item.get("label", ""), 80), "unit": text(item.get("unit", ""), 20),
                  "source": text(item.get("source", ""), 140)}
        if not metric["label"]:
            raise WorkspaceError("اكتب اسمًا لكل مؤشر إضافي.")
        for key in ("value", "target"):
            value = item.get(key)
            if key == "target" and (value is None or value == ""):
                metric[key] = None
                continue
            if isinstance(value, bool):
                raise WorkspaceError("قيمة المؤشر يجب أن تكون رقمًا.")
            try:
                value = float(value)
            except (ValueError, TypeError):
                raise WorkspaceError("أدخل قيمة رقمية صحيحة للمؤشر.") from None
            if not math.isfinite(value) or abs(value) > 1e12 or key == "target" and value <= 0:
                raise WorkspaceError("قيمة المؤشر أو هدفه خارج النطاق الصحيح.")
            metric[key] = value
        before = old.get(ident, {})
        metric["updatedAt"] = before.get("updatedAt", "") if all(before.get(k) == v for k, v in metric.items()) else now_iso()
        config["metrics"].append(metric)
    config["updatedAt"] = now_iso()
    return config


def _day(value):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=ZONE)
        return parsed.astimezone(ZONE).date().isoformat()
    except (ValueError, TypeError, AttributeError):
        return ""


def project_snapshot(projects, tasks, config, revision=0, now=None):
    """Only allowlisted aggregate fields leave the server; no files or contacts."""
    now = now or datetime.now(ZONE)
    today = now.date().isoformat()
    chosen = set(config.get("projectIds", []))
    projects = [p for p in projects if not chosen or p["id"] in chosen]
    known = {p["id"] for p in projects}
    tasks = [t for t in tasks if t.get("projectId") in known]
    done = [t for t in tasks if t.get("status") == "done"]
    due_today = [t for t in tasks if t.get("dueDate") == today]
    overdue = [t for t in tasks if t.get("status") != "done" and is_overdue(t, now)]
    statuses = Counter(t.get("status", "todo") for t in tasks)
    dates = [(now.date() - timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
    completions = Counter(_day(t.get("completedAt")) for t in done)
    progress = []
    for project in projects:
        relevant = [t for t in tasks if t.get("projectId") == project["id"]]
        finished = sum(t.get("status") == "done" for t in relevant)
        progress.append({"id": project["id"], "name": project["name"], "total": len(relevant), "done": finished,
                         "percent": round(finished / len(relevant) * 100) if relevant else None,
                         "overdue": sum(t in overdue for t in relevant)})
    upcoming = []
    if config.get("showTaskTitles"):
        for task in sorted((t for t in tasks if t.get("status") != "done"), key=lambda t: (t.get("dueDate") or "9999", t.get("dueTime") or "23:59"))[:5]:
            upcoming.append({"title": str(task.get("title", ""))[:180], "dueDate": task.get("dueDate", ""),
                             "dueTime": task.get("dueTime", ""), "status": STATUSES.get(task.get("status"), "جديدة")})
    return {"title": config["title"], "subtitle": config["subtitle"], "projects": progress,
            "total": len(tasks), "done": len(done), "percent": round(len(done) / len(tasks) * 100) if tasks else None,
            "todayTotal": len(due_today), "todayDone": sum(t.get("status") == "done" for t in due_today),
            "todayPercent": round(sum(t.get("status") == "done" for t in due_today) / len(due_today) * 100) if due_today else None,
            "overdue": len(overdue), "waiting": statuses["waiting_stakeholder"],
            "statuses": [{"label": label, "count": statuses[key], "key": key} for key, label in STATUSES.items()],
            "weekly": [{"date": day, "count": completions[day]} for day in dates], "upcoming": upcoming,
            "metrics": copy.deepcopy(config.get("metrics", [])), "updates": config.get("updates", ""),
            "sections": config["sections"], "rotationSeconds": config["rotationSeconds"], "powerbiUrl": config.get("powerbiUrl", ""),
            "checkedAt": now.isoformat(), "revision": revision,
            "lastChangedAt": max((str(t.get("updatedAt", "")) for t in tasks), default="")}


class ExecutiveStore:
    def __init__(self, store):
        self.store = store
        metadata.create_all(store.engine)
        try:
            with store.engine.begin() as conn:
                if conn.execute(select(settings.c.id).where(settings.c.id == "main")).first() is None:
                    conn.execute(insert(settings).values(id="main", payload=dumps(defaults()), revision=1))
        except IntegrityError:
            pass

    @staticmethod
    def can_manage(actor):
        return actor["role"] == "admin" or (actor.get("username") == "abdullah" and actor["role"] in ("file_manager", "manager"))

    def _field(self, name):
        if self.store.remote:
            return cast(workspaces.c.payload, JSONB)[name]
        return func.json_extract(workspaces.c.payload, "$." + name)

    def _row(self, token):
        statement = self.store._actor_statement(token).add_columns(
            settings.c.payload.label("display_settings"), settings.c.revision.label("display_revision"),
            workspaces.c.revision.label("source_revision"), self._field("projects").label("source_projects"),
            self._field("tasks").label("source_tasks")
        ).join(workspaces, workspaces.c.id == "main").join(settings, settings.c.id == "main")
        row = self.store._read_one(statement)
        if not row:
            raise Forbidden("سجّل الدخول لعرض الشاشة التنفيذية.")
        return row

    def read(self, token, now=None):
        row = self._row(token)
        config = defaults() | json.loads(row["display_settings"])
        projects, tasks = row["source_projects"], row["source_tasks"]
        if isinstance(projects, str): projects = json.loads(projects)
        if isinstance(tasks, str): tasks = json.loads(tasks)
        return project_snapshot(projects, tasks, config, row["source_revision"], now)

    def configuration(self, token):
        row = self._row(token)
        if not self.can_manage(dict(row)):
            raise Forbidden("إدارة الشاشة التنفيذية متاحة للأدمن وعبدالله فقط.")
        projects = row["source_projects"]
        if isinstance(projects, str): projects = json.loads(projects)
        return defaults() | json.loads(row["display_settings"]), row["display_revision"], [{"id": p["id"], "name": p["name"]} for p in projects]

    def save(self, token, raw, expected_revision):
        with self.store.transaction() as conn:
            actor = self.store._actor(conn, token)
            if not self.can_manage(actor):
                raise Forbidden("إدارة الشاشة التنفيذية متاحة للأدمن وعبدالله فقط.")
            current = conn.execute(select(settings).where(settings.c.id == "main")).mappings().one()
            if current["revision"] != expected_revision:
                raise Conflict("تغيرت إعدادات الشاشة؛ حدّث الصفحة قبل الحفظ.")
            projects = conn.execute(select(self._field("projects")).where(workspaces.c.id == "main")).scalar_one()
            if isinstance(projects, str): projects = json.loads(projects)
            config = validate_config(raw, {p["id"] for p in projects}, json.loads(current["payload"]))
            result = conn.execute(update(settings).where(settings.c.id == "main", settings.c.revision == expected_revision)
                                  .values(payload=dumps(config), revision=expected_revision + 1))
            if result.rowcount != 1:
                raise Conflict("تغيرت إعدادات الشاشة؛ حدّث الصفحة قبل الحفظ.")
            self.store._log(conn, actor, "تحديث الشاشة التنفيذية")


def powerbi_workbook(snapshot):
    from openpyxl import Workbook
    book = Workbook()
    book.remove(book.active)
    tables = {"ProjectProgress": (["Project", "TotalTasks", "CompletedTasks", "CompletionPercent", "OverdueTasks"],
                                [[p["name"], p["total"], p["done"], p["percent"], p["overdue"]] for p in snapshot["projects"]]),
              "TaskStatuses": (["Status", "Count"], [[s["label"], s["count"]] for s in snapshot["statuses"]]),
              "DailyCompletions": (["Date", "CompletedTasks"], [[d["date"], d["count"]] for d in snapshot["weekly"]]),
              "CustomKPIs": (["KPI", "Value", "Target", "Unit", "Source", "UpdatedAt"],
                             [[m["label"], m["value"], m["target"], m["unit"], m["source"], m["updatedAt"]] for m in snapshot["metrics"]])}
    for name, (headers, rows) in tables.items():
        sheet = book.create_sheet(name)
        sheet.append(headers)
        for row in rows:
            sheet.append(row)
            for cell in sheet[sheet.max_row]:
                if isinstance(cell.value, str): cell.data_type = "s"  # Never export formula injection.
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
    output = io.BytesIO()
    book.save(output)
    return output.getvalue()
