"""A kiosk display and a separate, restricted editor for its published content."""
from __future__ import annotations

import math
from urllib.parse import urlsplit, urlunsplit

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from executive import ExecutiveStore, PAGE, SECTIONS, powerbi_workbook
from executive_view import CSS, display_html
from workspace import Forbidden, WorkspaceError

APP_URL = "https://good-day-u746re6m8xcjubhn5wtw5x.streamlit.app/"


@st.cache_resource
def open_executive(store_generation, repo_generation, _store, _repo_class):
    return _repo_class(_store)


def repository(store):
    return open_executive(id(store), id(ExecutiveStore), store, ExecutiveStore)


def display_url(current=None):
    parsed = urlsplit(current or APP_URL)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        parsed = urlsplit(APP_URL)
    return urlunsplit((parsed.scheme, parsed.netloc, "/", "view=executive", ""))


def render_display(store, token):
    repo = repository(store)
    st.html(CSS)
    # No sidebar, account administration, working records or mutation callbacks
    # are mounted in this route, even for an app administrator.
    @st.fragment(run_every="30s")
    def live():
        try:
            snapshot = repo.read(token)
        except Forbidden:
            st.error("انتهت جلسة العرض. حدّث الصفحة وسجّل الدخول من جديد.")
            return
        except Exception:
            st.warning("تعذر تحديث المؤشرات الآن. ستُعاد المحاولة تلقائيًا؛ لا توجد مزامنة مؤكدة لهذا العرض.")
            return
        st.html(display_html(snapshot), unsafe_allow_javascript=True)
        if snapshot["powerbiUrl"]:
            with st.expander("تقرير Microsoft Power BI", expanded=False):
                st.caption("عرض آمن بحساب Microsoft المصرّح له. تحديث التقرير وفق إعدادات Power BI.")
                components.iframe(snapshot["powerbiUrl"], height=760, scrolling=True)
    live()
    with st.popover("خيارات الجلسة"):
        if st.button("تسجيل الخروج", key="executive_logout"):
            from components import end_session
            end_session(store, token)


def _cell(value, default=""):
    if value is None:
        return default
    try:
        if bool(pd.isna(value)):
            return default
    except (TypeError, ValueError):
        pass
    return value


def settings_page(store, token, actor):
    if not ExecutiveStore.can_manage(actor):
        raise Forbidden("إدارة الشاشة التنفيذية متاحة للأدمن وعبدالله فقط.")
    repo = repository(store)
    latest, latest_version, projects = repo.configuration(token)
    baseline_key = "executive_form_baseline_" + actor["id"]
    if baseline_key not in st.session_state:
        st.session_state[baseline_key] = (latest, latest_version)
    config, version = st.session_state[baseline_key]
    names = {p["id"]: p["name"] for p in projects}
    # A deleted selected project must not silently turn into an "all projects"
    # scope. Retain the selection until the editor explicitly replaces it.
    for ident in config["projectIds"]:
        names.setdefault(ident, "مشروع لم يعد متاحًا")
    url = display_url(st.context.url)
    st.subheader("إدارة المرصد التنفيذي")
    st.write("شاشة مستقلة للقيادة، تتحدث تلقائيًا من المهام. أضف هنا المؤشرات والمستجدات التي تريد إظهارها.")
    left, right = st.columns([3, 1])
    left.code(url, language=None)
    right.link_button("فتح شاشة القراءة", url, width="stretch")
    st.caption("الرابط يتطلب تسجيل الدخول. أنشئ للرئيس التنفيذي والنائب حسابات بدور «مشاهد تنفيذي» من صفحة الأعضاء؛ تعرض الشاشة فقط.")
    if latest_version != version:
        st.warning("حُدّثت الشاشة لدى مستخدم آخر. حمّل أحدث الإعدادات قبل متابعة التعديل.")
        if st.button("تحميل أحدث إعدادات الشاشة"):
            st.session_state.pop(baseline_key, None)
            st.rerun()
    with st.form("executive_settings_" + str(version)):
        basics, metrics_tab, updates_tab, powerbi_tab = st.tabs(["محتوى الشاشة", "مؤشرات إضافية", "مستجدات القيادة", "Microsoft Power BI"])
        with basics:
            title = st.text_input("عنوان الشاشة", config["title"], max_chars=100)
            subtitle = st.text_input("وصف مختصر", config["subtitle"], max_chars=200)
            project_ids = st.multiselect("المشاريع المعروضة — اتركها فارغة لعرض الجميع", list(names),
                                         default=config["projectIds"], format_func=names.get)
            sections = st.multiselect("أقسام شاشة العرض", list(SECTIONS), default=config["sections"], format_func=SECTIONS.get)
            show_titles = st.checkbox("إظهار عناوين المهام في قسم الأولويات القادمة", value=config["showTaskTitles"])
            st.caption("العرض الافتراضي يقتصر على المؤشرات وأسماء المشاريع. الملفات وجهات الاتصال وملاحظات المهام لا تُعرض.")
            rotation = st.slider("مدة التنقل بين صفحات العرض بالثواني", 15, 120, config["rotationSeconds"], step=5)
        with metrics_tab:
            st.write("أضف مؤشرات غير موجودة في المهام، مثل عدد المراكز المستهدفة أو نسبة التوثيق. تظهر بوضوح كمؤشرات بتحديث يدوي.")
            rows = [{key: m.get(key) for key in ("id", "label", "value", "target", "unit", "source")} for m in config["metrics"]]
            frame = pd.DataFrame(rows, columns=["id", "label", "value", "target", "unit", "source"])
            edited = st.data_editor(frame, num_rows="dynamic", hide_index=True, width="stretch", key="executive_metrics_" + str(version),
                column_config={"id": None, "label": st.column_config.TextColumn("اسم المؤشر", required=True),
                               "value": st.column_config.NumberColumn("القيمة الحالية", required=True),
                               "target": st.column_config.NumberColumn("المستهدف — اختياري", min_value=0.001),
                               "unit": st.column_config.TextColumn("الوحدة"), "source": st.column_config.TextColumn("المصدر أو ملاحظة")})
        with updates_tab:
            updates = st.text_area("ملخص قيادي أو إنجازات أو قرارات مطلوبة", config["updates"], max_chars=5000, height=210)
            st.caption("يظهر النص المحفوظ في شاشة المستجدات القيادية كما كتبته.")
        with powerbi_tab:
            st.write("أضف تقرير Microsoft Power BI المنشور عبر Embed report ثم Website or portal. صلاحيات التقرير وتسجيل الدخول تحكمها Microsoft.")
            powerbi = st.text_input("رابط Power BI الآمن — اختياري", config["powerbiUrl"], placeholder="https://app.powerbi.com/reportEmbed?reportId=…")
            st.caption("لا يُقبل رابط Publish to web العام. ربط التقرير لا يحوّل البيانات إلى نشر عام.")
        save = st.form_submit_button("حفظ وتحديث شاشة القيادة", type="primary", width="stretch")
    if save:
        custom = []
        for item in edited.to_dict("records"):
            item = {k: _cell(v, None if k in ("target", "value") else "") for k, v in item.items()}
            if not item.get("label") and item.get("value") is None:
                continue
            custom.append(item)
        try:
            repo.save(token, {"title": title, "subtitle": subtitle, "projectIds": project_ids, "sections": sections,
                       "showTaskTitles": show_titles, "rotationSeconds": rotation, "updates": updates,
                       "powerbiUrl": powerbi, "metrics": custom}, version)
        except WorkspaceError as exc:
            st.error(str(exc))
        else:
            st.session_state.pop(baseline_key, None)
            st.session_state["flash"] = "حُدّثت شاشة القيادة. تظهر الإضافات في العرض خلال 30 ثانية."
            st.rerun()
    with st.expander("بيانات المؤشرات لـ Power BI"):
        st.write("نسخة Excel مجمعة لإعداد تقرير Power BI. هذه نسخة وقت التنزيل؛ الشاشة المباشرة تستمر بالتحديث من المنصة.")
        def export():
            repo.configuration(token)  # Recheck live administrative authorization.
            return powerbi_workbook(repo.read(token))
        st.download_button("تنزيل بيانات المؤشرات — Excel", export, "Gday_Executive_PowerBI.xlsx",
                           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", on_click="ignore")
