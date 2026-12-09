import copy
import io
import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from openpyxl import load_workbook
from sqlalchemy import event, update
from streamlit.testing.v1 import AppTest

from executive import ExecutiveStore, PAGE, defaults, powerbi_workbook, project_snapshot, secure_powerbi_url, validate_config
from executive_view import display_html
from workspace import Conflict, Forbidden, Store, WorkspaceError, ZONE, users
from tests.test_workspace import workspace, task, make_user
from tests.test_ui import healthy


def test_real_task_progress_is_scoped_and_daily_percent_is_not_historical():
    now = datetime(2026, 12, 9, 13, 0, tzinfo=ZONE)
    projects = [{"id": "p", "name": "المشروع الأول"}, {"id": "other", "name": "غير معروض"}]
    tasks = [task("done") | {"projectId": "p", "status": "done", "dueDate": "2026-12-08", "completedAt": "2026-12-08T20:00:00+03:00"},
             task("today") | {"projectId": "p", "dueDate": "2026-12-09", "dueTime": "15:00"},
             task("old") | {"projectId": "p", "dueDate": "2026-12-08"},
             task("hidden") | {"projectId": "other", "title": "private title", "notes": "private notes"}]
    config = defaults() | {"projectIds": ["p"]}
    result = project_snapshot(projects, tasks, config, now=now)
    assert (result["total"], result["done"], result["percent"], result["todayPercent"], result["overdue"]) == (3, 1, 33, 0, 1)
    assert result["weekly"][-2]["count"] == 1
    assert "private" not in json.dumps(result)
    assert not result["upcoming"]
    assert "members" not in result and "files" not in result and "tasks" not in result
    next_day = project_snapshot(projects, tasks, config, now=now + timedelta(days=1))
    assert next_day["todayPercent"] is None


def test_projection_reads_current_changes_without_transferring_file_contents(workspace):
    store, token = workspace
    repo = ExecutiveStore(store)
    store.put(token, "tasks", task("one"))
    store.put(token, "files", {"id": "secret", "title": "private file", "type": "doc", "projectId": "p_general", "text": "DO-NOT-EXPOSE" * 5000})
    queries = []
    event.listen(store.engine, "before_cursor_execute", lambda conn, cursor, statement, parameters, context, many: queries.append(statement))
    result = repo.read(token)
    assert len(queries) == 1
    assert result["total"] == 1 and result["done"] == 0
    assert "DO-NOT-EXPOSE" not in json.dumps(result)
    other = Store(str(store.engine.url))
    record = other.read(token)[0]["tasks"][0]
    other.put(token, "tasks", record | {"status": "done"}, record["version"])
    assert repo.read(token)["done"] == 1
    store.logout(token)
    with pytest.raises(Forbidden): repo.read(token)


@pytest.mark.parametrize("role", ["manager", "member", "file_manager", "viewer", "agent", "executive_viewer"])
def test_settings_are_restricted_and_viewers_have_no_write_capability(workspace, role):
    store, owner = workspace
    repo = ExecutiveStore(store)
    _, token = make_user(store, owner, role, edit=role == "agent")
    assert repo.read(token)["total"] == 0
    with pytest.raises(Forbidden): repo.configuration(token)
    with pytest.raises(Forbidden): repo.save(token, defaults(), 1)
    if role == "executive_viewer":
        with pytest.raises(Forbidden): store.put(token, "tasks", task("blocked"))
        with pytest.raises(Forbidden): store.add_files(token, [])
        with pytest.raises(Forbidden): store.create_user(token, "bad", "bad", "Long-test-password", "admin")


def test_abdullah_can_curate_display_and_revision_checks_prevent_overwrite(workspace):
    store, owner = workspace
    repo = ExecutiveStore(store)
    ident = store.create_user(owner, "abdullah", "Abdullah", "QA-dashboard-password-743!", "file_manager")
    token = store.login("abdullah", "QA-dashboard-password-743!")
    config, revision, projects = repo.configuration(token)
    config.update(title="مؤشرات القيادة", metrics=[{"id": "k1", "label": "المراكز", "value": 12, "target": 57, "unit": "مركز", "source": "المتابعة"}])
    repo.save(token, config, revision)
    assert repo.read(token)["metrics"][0]["value"] == 12
    with pytest.raises(Conflict): repo.save(owner, config, revision)
    with store.engine.begin() as conn:
        conn.execute(update(users).where(users.c.id == ident).values(role="member"))
    with pytest.raises(Forbidden): repo.save(token, config, revision + 1)


@pytest.mark.parametrize("url", ["http://app.powerbi.com/reportEmbed?reportId=x", "https://app.powerbi.com/view?r=public",
                                 "https://app.powerbi.com.evil.test/reportEmbed?reportId=x", "https://user@app.powerbi.com/reportEmbed?reportId=x",
                                 "javascript:alert(1)", "https://app.powerbi.com/reportEmbed?reportId=not-a-guid"])
def test_public_or_untrusted_powerbi_urls_are_not_embedded(url):
    with pytest.raises(WorkspaceError): secure_powerbi_url(url)


def test_secure_powerbi_embed_and_custom_metric_validation():
    url = "https://app.powerbi.com/reportEmbed?reportId=01234567-1234-1234-1234-123456789abc"
    assert "autoAuth=true" in secure_powerbi_url(url)
    with pytest.raises(WorkspaceError): validate_config(defaults() | {"projectIds": ["unknown"]}, {"p"})
    for value in (float("nan"), float("inf"), True):
        with pytest.raises(WorkspaceError):
            validate_config(defaults() | {"metrics": [{"label": "KPI", "value": value}]}, {"p"})


def test_display_html_escapes_published_text_and_keeps_zero_values_visible():
    config = defaults() | {"title": '<img src=x onerror="alert(1)">', "updates": "<script>alert(99)</script>",
                          "sections": ["updates"]}
    snapshot = project_snapshot([], [], config)
    body = display_html(snapshot)
    assert '<img src=x' not in body and '&lt;img src=x' in body
    assert '<script>alert(99)' not in body and '&lt;script&gt;alert(99)' in body
    assert '<strong class="ex-number">0</strong>' in body
    assert "لا توجد مهام مستحقة اليوم" in body
    assert 'data-ex-fullscreen' in body


def test_powerbi_export_contains_only_aggregates_and_no_executable_formulas():
    config = defaults() | {"metrics": [{"label": "=HYPERLINK(bad)", "value": 5, "target": 10,
                                       "unit": "count", "source": "source", "updatedAt": "2026-12-09"}]}
    data = project_snapshot([{"id": "p", "name": "=1+2"}], [], config)
    book = load_workbook(io.BytesIO(powerbi_workbook(data)))
    assert set(book.sheetnames) == {"ProjectProgress", "TaskStatuses", "DailyCompletions", "CustomKPIs"}
    assert book["CustomKPIs"]["A2"].data_type == "s"
    assert book["ProjectProgress"]["A2"].data_type == "s"


def app_for(store, token, monkeypatch, *, executive=True):
    monkeypatch.setenv("DATABASE_URL", str(store.engine.url))
    monkeypatch.setenv("GDAY_LOCAL_MODE", "true")
    app = AppTest.from_file(str(Path(__file__).parents[1] / "app.py"), default_timeout=20)
    if token: app.session_state["token"] = token
    if executive: app.query_params["view"] = "executive"
    return app.run()


def test_standalone_url_never_mounts_edit_controls_even_for_admin(workspace, monkeypatch):
    store, token = workspace
    store.put(token, "tasks", task("visible"))
    app = app_for(store, token, monkeypatch)
    healthy(app)
    assert not list(app.sidebar.radio) and not list(app.sidebar.button)
    assert not any("مهمة جديدة" in b.label or "حفظ" in b.label or "حذف" in b.label for b in app.button)
    assert any("gday-executive-display" in element.proto.body for element in app.get("html"))
    assert store.read(token)[0]["tasks"][0]["status"] == "todo"


def test_executive_account_is_forced_to_readonly_display_at_normal_app_url(workspace, monkeypatch):
    store, owner = workspace
    _, token = make_user(store, owner, "executive_viewer")
    app = app_for(store, token, monkeypatch, executive=False)
    healthy(app)
    assert not list(app.sidebar.radio) and not list(app.sidebar.button)
    assert any("gday-executive-display" in element.proto.body for element in app.get("html"))


def test_display_session_can_sign_out_without_any_editing_controls(workspace, monkeypatch):
    store, owner = workspace
    _, token = make_user(store, owner, "executive_viewer")
    app = app_for(store, token, monkeypatch)
    next(button for button in app.button if button.label == "تسجيل الخروج").click().run()
    healthy(app)
    assert any(field.label == "اسم المستخدم" for field in app.text_input)
    with pytest.raises(Forbidden): store.actor(token)


def test_guest_receives_login_instead_of_dashboard_data(workspace, monkeypatch):
    store, owner = workspace
    store.put(owner, "projects", {"id": "sensitive", "name": "PRIVATE-PROJECT-NAME"})
    app = app_for(store, None, monkeypatch)
    healthy(app)
    assert any(field.label == "اسم المستخدم" for field in app.text_input)
    assert not any("gday-executive-display" in element.proto.body for element in app.get("html"))
    assert "PRIVATE-PROJECT-NAME" not in str(app)


def test_management_section_is_available_to_admin_and_hidden_from_member(workspace, monkeypatch):
    store, owner = workspace
    app = app_for(store, owner, monkeypatch, executive=False)
    app.radio(key="navigation").set_value(PAGE).run()
    healthy(app)
    assert any(field.label == "عنوان الشاشة" for field in app.text_input)
    _, member = make_user(store, owner, "member")
    app = app_for(store, member, monkeypatch, executive=False)
    assert PAGE not in app.radio(key="navigation").options


def test_management_form_publishes_edits_without_changing_work_records(workspace, monkeypatch):
    store, owner = workspace
    before = store.read(owner)
    app = app_for(store, owner, monkeypatch, executive=False)
    app.radio(key="navigation").set_value(PAGE).run()
    next(field for field in app.text_input if field.label == "عنوان الشاشة").set_value("مؤشرات فريقنا")
    next(field for field in app.text_area if field.label.startswith("ملخص قيادي")).set_value("مستجد جديد")
    next(button for button in app.button if button.label == "حفظ وتحديث شاشة القيادة").click().run()
    healthy(app)
    snapshot = ExecutiveStore(store).read(owner)
    assert snapshot["title"] == "مؤشرات فريقنا" and snapshot["updates"] == "مستجد جديد"
    assert store.read(owner) == before


def test_stale_browser_form_cannot_overwrite_newer_executive_content(workspace, monkeypatch):
    store, owner = workspace
    repo = ExecutiveStore(store)
    app = app_for(store, owner, monkeypatch, executive=False)
    app.radio(key="navigation").set_value(PAGE).run()
    next(field for field in app.text_input if field.label == "عنوان الشاشة").set_value("تعديل قديم")
    current, version, _ = repo.configuration(owner)
    repo.save(owner, current | {"title": "التعديل الأحدث"}, version)
    next(button for button in app.button if button.label == "حفظ وتحديث شاشة القيادة").click().run()
    assert any("تغيرت إعدادات الشاشة" in error.value for error in app.error)
    assert repo.read(owner)["title"] == "التعديل الأحدث"
