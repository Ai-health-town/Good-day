"""Native widgets and shared dialogs. Every mutation is checked by Store."""
import base64
import copy
import json
from datetime import date
from pathlib import Path
import pandas as pd
import streamlit as st
from filetools import docx_bytes, file_sheets, file_text, sheet_bytes
from image_tools import file_kind
from contacttools import phone_parts, phone_html, matches_contact, contact_emails, task_contact_ids
from foldertools import folder_labels
from task_schedule import REMINDER_OPTIONS, DAY_PERIODS, ScheduleError, clock_parts, clock_value
from workspace import ROLES, STATUSES, PRIORITIES, Store, WorkspaceError, Forbidden, now_iso, today_iso, uid
COOKIE = "gday_session_v2"

def flash(message):
    st.session_state["flash"] = message
    st.rerun()


def perform(call, message="تم الحفظ", *, reopen_task=None, reopen_record=None, refresh_tasks=False):
    try:
        call()
    except (WorkspaceError, ScheduleError) as exc:
        st.error(str(exc))
        return False
    if refresh_tasks:
        st.session_state["refresh_task_table"] = True
    if reopen_record:
        st.session_state["search_target"] = reopen_record
    elif reopen_task:
        st.session_state["search_target"] = ("tasks", reopen_task)
    flash(message)


def lookup(records, ident, default="غير معين"):
    return next((x.get("name", x.get("title", default)) for x in records if x["id"] == ident), default)


def download_data(store, token, build):
    """Generate only on download, after checking that the session is still live."""
    def prepare():
        store.actor(token)
        return build()
    return prepare


def record_picker(label, records, value="", empty=True, key=None, disabled=False):
    options = ([""] if empty else []) + [x["id"] for x in records]
    if not options:
        options = [""]
    return st.selectbox(label, options, index=options.index(value) if value in options else 0,
                        format_func=lambda v: lookup(records, v, "بدون تحديد"), key=key, disabled=disabled)


def enum_picker(label, choices, value=None, key=None):
    options = list(choices)
    return st.selectbox(label, options, index=options.index(value) if value in options else 0, format_func=choices.get, key=key)


def library_folder_picker(state, project_id, value="", *, label="المجلد", key=None, disabled=False):
    folders = [f for f in state.get("folders", []) if f.get("projectId") == project_id]
    labels = folder_labels(folders)
    choices = [""] + sorted(labels, key=lambda ident: labels[ident].casefold())
    return st.selectbox(label, choices, index=choices.index(value) if value in choices else 0,
                        format_func=lambda ident: labels.get(ident, "المكتبة الرئيسية"), key=key, disabled=disabled)


def paged_records(records, *, key, signature, page_size=12):
    """Bound widget/DOM work while keeping every result reachable and filters local."""
    page_key, signature_key = key + "_page", key + "_filter"
    pages = max(1, (len(records) + page_size - 1) // page_size)
    if st.session_state.get(signature_key) != signature:
        st.session_state[signature_key] = signature
        st.session_state[page_key] = 1
    if not 1 <= st.session_state.get(page_key, 1) <= pages:
        st.session_state[page_key] = 1
    if pages > 1:
        info, control = st.columns([4, 1])
        page = control.number_input("الصفحة", min_value=1, max_value=pages, step=1, key=page_key)
        start = (page - 1) * page_size
        info.caption(f"{start + 1}–{min(start + page_size, len(records))} من {len(records)} · الصفحة {page} من {pages}")
        return records[start:start + page_size]
    st.caption(f"{len(records)} نتيجة")
    return records


def task_time_input(label, value="", *, key, disabled=False):
    clock, period = clock_parts(value)
    clock_slot, period_slot = st.columns([1.6, 1])
    clock = clock_slot.text_input(label, clock, placeholder="07:30", max_chars=5, disabled=disabled,
                                 help="الساعة من ١ إلى ١٢ والدقائق من ٠٠ إلى ٥٩. اتركه فارغًا إذا لم تحدد وقتًا.", key=key + "_clock")
    period = period_slot.selectbox("صباح / مساء", DAY_PERIODS, index=DAY_PERIODS.index(period), disabled=disabled, key=key + "_period")
    return clock, period


def task_delete_control(store, token, actor, task, *, key, slot=st):
    if not store.can_delete_tasks(actor):
        slot.button("حذف المهمة", icon=":material/delete:", disabled=True, width="stretch",
                    help="حذف المهام متاح لمدير المساحة ومشرف الفريق وعبدالله.", key="task_delete_disabled_" + key)
        return
    suffix = key + "_" + task["id"] + "_" + str(task.get("version", 1))
    with slot.popover("حذف المهمة", icon=":material/delete:", width="stretch", key="delete_task_" + suffix):
        st.write("حذف المهمة: " + task["title"])
        st.caption("يشمل الحذف خطوات المهمة وتعليقاتها. الملفات المرتبطة تبقى في المكتبة.")
        confirmed = st.checkbox("تأكيد حذف هذه المهمة", key="confirm_task_" + suffix)
        if st.button("حذف المهمة نهائيًا", disabled=not confirmed, key="remove_task_" + suffix):
            perform(lambda: store.remove(token, "tasks", task["id"], task.get("version", 1)), "حُذفت المهمة", refresh_tasks=True)


def file_delete_control(store, token, actor, record, *, slot=st):
    if not store.can_delete_files(actor):
        return
    suffix = record["id"] + "_" + str(record.get("version", 1))
    with slot.popover("حذف الملف", icon=":material/delete:", width="stretch", key="delete_file_" + suffix):
        st.write("حذف الملف: " + record["title"])
        st.caption("يُحذف الملف من المكتبة وروابطه بالمهام والدردشات. تُحفظ نقطة رجوع قبل الحذف.")
        confirmed = st.checkbox("تأكيد حذف الملف", key="confirm_file_" + suffix)
        if st.button("حذف الملف من المكتبة", disabled=not confirmed, key="remove_file_" + suffix):
            perform(lambda: store.remove(token, "files", record["id"], record.get("version", 1)), "حُذف الملف من المكتبة")


def record_comments(store, token, state, actor, collection, original, editable):
    for index, comment in enumerate(original.get("comments", [])):
        key = collection + "_" + original["id"] + "_" + str(index) + "_" + str(original.get("version", 1))
        with st.container(border=True):
            body, action = st.columns([7, 1.4], vertical_alignment="top")
            label = lookup(state["members"], comment.get("authorId")) + " · " + str(comment.get("time", ""))
            if comment.get("editedAt"):
                label += " · مُعدّل"
            body.caption(label)
            body.text(str(comment.get("text", "")))
            if editable:
                with action.popover("تعديل", icon=":material/edit:", key="edit_comment_" + key):
                    with st.form("edit_comment_form_" + key):
                        text = st.text_area("نص التعليق", str(comment.get("text", "")), max_chars=5000, height=130)
                        if st.form_submit_button("حفظ تعديل التعليق", type="primary"):
                            if not text.strip():
                                st.error("اكتب نص التعليق قبل الحفظ.")
                            else:
                                modified = copy.deepcopy(original)
                                modified["comments"][index].update(text=text.strip(), editedAt=now_iso(), editedBy=actor["member_id"])
                                perform(lambda: store.put(token, collection, modified, original.get("version", 1)),
                                        "حُفظ تعديل التعليق", reopen_record=(collection, original["id"]), refresh_tasks=collection == "tasks")


def end_session(store, token, all_sessions=False):
    try:
        store.logout(token, all_sessions)
    except Forbidden:
        pass
    st.session_state.clear()
    st.session_state["block_cookie"] = True
    st.session_state["delete_cookie"] = True
    st.rerun()


@st.dialog("حفظ اليوم", width="large")
def end_day(store, token, state, actor):
    st.write("كل تعديل تحفظه محفوظ مباشرة في المنصة. نسخة اليوم تجمع المهام والملفات والمحادثات وتسليم اليوم في ملف واحد.")
    st.download_button("تنزيل نسخة اليوم كاملة — JSON", download_data(store, token, lambda: store.backup_bytes(state)), file_name=f"Gday_{today_iso()}.json", mime="application/json", type="primary", width="stretch", on_click="ignore")
    st.caption("النسخة لا تحتوي كلمات المرور أو جلسات الدخول. تُستعاد من زر بداية اليوم.")
    if any(f.get("object") for f in state["files"]):
        backup_revision = store.read(token)[1]
        st.info("النسخة الخفيفة تحفظ روابط الأصول الخاصة وتحتاج مخزن Neon نفسه. لإنشاء نسخة مستقلة بالأصول اضغط الإعداد أدناه (حتى 30 ميجابايت). محادثات AI الخاصة تُصدّر من مركز المساعد.")
        if st.button("إعداد نسخة تشمل الملفات الأصلية", key="prepare_portable_backup"):
            try:
                st.session_state["portable_backup"] = (backup_revision, store.export_with_originals(token))
            except WorkspaceError as exc:
                st.error(str(exc))
        portable = st.session_state.get("portable_backup")
        if portable and portable[0] == backup_revision:
            st.download_button("تنزيل النسخة المستقلة بالأصول", portable[1], f"Gday_portable_{today_iso()}.json", "application/json", on_click="ignore")
    if actor["role"] in ("admin", "manager"):
        if st.button("حفظ نقطة رجوع داخل المنصة", width="stretch"):
            perform(lambda: store.save_snapshot(token, "نهاية يوم " + today_iso()), "حُفظت نسخة اليوم داخل المنصة")
        saved = store.list_snapshots(token)
        if saved:
            st.markdown("**آخر نقاط الرجوع**")
            selected = st.selectbox("اختيار نسخة محفوظة", saved, format_func=lambda v: f"{v['at'][:16]} · {v['label']}")
            st.download_button("تنزيل نقطة الرجوع المختارة", lambda: store.snapshot_bytes(token, selected["id"]), f"Gday_restore_{selected['at'][:10]}.json", "application/json", on_click="ignore")
            st.caption("تُحفظ آخر 14 نقطة رجوع. لاستعادة واحدة، نزّلها وارفعها في بداية اليوم.")


@st.dialog("إعدادات حسابي", width="large")
def account_settings(store, token):
    with st.form("change_password", clear_on_submit=True):
        old = st.text_input("كلمة المرور الحالية", type="password")
        new = st.text_input("كلمة المرور الجديدة — 12 حرفًا على الأقل", type="password")
        again = st.text_input("تأكيد كلمة المرور الجديدة", type="password")
        submitted = st.form_submit_button("تغيير كلمة المرور")
    if submitted:
        if new != again:
            st.error("كلمتا المرور غير متطابقتين.")
        else:
            try:
                store.change_password(token, old, new)
            except WorkspaceError as exc:
                st.error(str(exc))
            else:
                end_session(store, token)
    if st.button("تسجيل الخروج من جميع أجهزتي"):
        end_session(store, token, all_sessions=True)


@st.dialog("تفاصيل المهمة", width="large")
def edit_task(store, token, state, actor, original=None):
    draft_id = st.session_state.setdefault("task_new_id", uid("t_")) if original is None else None
    task = copy.deepcopy(original) if original else {"id": draft_id, "title": "", "projectId": state["projects"][0]["id"],
        "assigneeId": actor["member_id"], "status": "todo", "priority": "medium", "dueDate": today_iso(),
        "estimatedMinutes": 30, "notes": "", "subtasks": [], "comments": []}
    editable = store.can_edit(actor)
    if original:
        _, danger = st.columns([4, 1.4])
        task_delete_control(store, token, actor, original, key="dialog", slot=danger)
    with st.form("task_editor_" + task["id"]):
        title = st.text_input("عنوان المهمة", task["title"], disabled=not editable, max_chars=1000)
        a, b = st.columns(2)
        with a:
            project = record_picker("المشروع", state["projects"], task.get("projectId"), empty=False)
            status = enum_picker("حالة المهمة", STATUSES, task.get("status"))
            due = st.date_input("موعد المهمة", value=date.fromisoformat(task["dueDate"]) if task.get("dueDate") else None)
            due_clock, due_period = task_time_input("وقت الاستحقاق — بتوقيت الرياض", task.get("dueTime", ""),
                                                   key="due_" + task["id"] + "_" + str(task.get("version", 0)), disabled=not editable)
        with b:
            assignee = record_picker("المسؤول عن المهمة", state["members"], task.get("assigneeId"))
            priority = enum_picker("أولوية المهمة", PRIORITIES, task.get("priority"))
            minutes = st.number_input("الوقت المتوقع بالدقائق", 0, 100000, min(100000, max(0, int(task.get("estimatedMinutes") or 30))), step=15)
        reminder, before = st.columns(2)
        reminder_enabled = reminder.checkbox("تنبيه صوتي للمهمة", value=task.get("reminderEnabled", False), disabled=not editable)
        reminder_minutes = before.selectbox("التنبيه قبل", list(REMINDER_OPTIONS), index=list(REMINDER_OPTIONS).index(task.get("reminderMinutes", 15)), format_func=REMINDER_OPTIONS.get, disabled=not editable)
        st.caption("التنبيه للمسؤول عن المهمة؛ وإن لم تُسند، لمن أنشأها. فعّل الصوت من أعلى الصفحة واترك المنصة مفتوحة؛ قد يؤخر المتصفح التنبيه في الخلفية.")
        contact_options = [record["id"] for record in state["stakeholders"]]
        stakeholders = st.multiselect("الأشخاص وجهات التواصل", contact_options,
            default=[ident for ident in task_contact_ids(task) if ident in contact_options],
            format_func=lambda ident: lookup(state["stakeholders"], ident),
            placeholder="اختر شخصًا أو جهة، ويمكنك اختيار أكثر من واحد…", disabled=not editable,
            key="task_contacts_" + task["id"] + "_" + str(task.get("version", 0)))
        file_id = record_picker("ملف مرتبط بالمهمة", state["files"], task.get("attachedFileId", ""))
        notes = st.text_area("ملاحظات المهمة", task.get("notes", ""), height=100)
        if st.form_submit_button("حفظ المهمة", type="primary", disabled=not editable, width="stretch"):
            task.update(title=title.strip(), projectId=project, assigneeId=assignee, status=status, priority=priority,
                        dueDate=due.isoformat() if due else "",
                        reminderEnabled=reminder_enabled, reminderMinutes=reminder_minutes,
                        estimatedMinutes=minutes, notes=notes, stakeholderIds=stakeholders, attachedFileId=file_id)
            def save_task():
                task["dueTime"] = clock_value(due_clock, due_period)
                store.put(token, "tasks", task, original.get("version", 1) if original else None)
                if original is None:
                    st.session_state.pop("task_new_id", None)
            perform(save_task, "حُفظت المهمة", refresh_tasks=True)
    if not original:
        return
    st.markdown("**الخطوات الفرعية**")
    subtasks = task.get("subtasks", [])
    if not subtasks:
        st.caption("لا توجد خطوات فرعية بعد.")
    for sub in subtasks:
        subkey = task["id"] + "_" + str(sub.get("id")) + "_" + str(task.get("version", 1))
        check, edit, remove = st.columns([6, 1.2, 1.2], vertical_alignment="center")
        checked = check.checkbox(str(sub.get("text", "")), value=bool(sub.get("done")), key="sub_" + subkey, disabled=not editable)
        if checked != bool(sub.get("done")):
            modified = copy.deepcopy(original)
            for row in modified["subtasks"]:
                if row["id"] == sub["id"]:
                    row["done"] = checked
            perform(lambda: store.put(token, "tasks", modified, original.get("version", 1)), "حُدّثت حالة الخطوة", reopen_task=task["id"], refresh_tasks=True)
        if editable:
            with edit.popover("تعديل", icon=":material/edit:", key="edit_sub_" + subkey):
                with st.form("edit_sub_form_" + subkey):
                    subtext = st.text_input("نص الخطوة", str(sub.get("text", "")), max_chars=2000)
                    if st.form_submit_button("حفظ الخطوة", type="primary"):
                        if not subtext.strip():
                            st.error("اكتب نص الخطوة قبل الحفظ.")
                        else:
                            modified = copy.deepcopy(original)
                            for row in modified["subtasks"]:
                                if row["id"] == sub["id"]:
                                    row["text"] = subtext.strip()
                            perform(lambda: store.put(token, "tasks", modified, original.get("version", 1)), "حُفظ تعديل الخطوة", reopen_task=task["id"], refresh_tasks=True)
            with remove.popover("حذف", icon=":material/delete:", key="delete_sub_" + subkey):
                st.write("حذف الخطوة: " + str(sub.get("text", "")))
                confirmed = st.checkbox("تأكيد حذف الخطوة", key="confirm_sub_" + subkey)
                if st.button("حذف الخطوة نهائيًا", disabled=not confirmed, key="remove_sub_" + subkey):
                    modified = copy.deepcopy(original)
                    modified["subtasks"] = [row for row in modified["subtasks"] if row["id"] != sub["id"]]
                    perform(lambda: store.put(token, "tasks", modified, original.get("version", 1)), "حُذفت الخطوة الفرعية", reopen_task=task["id"], refresh_tasks=True)
    if editable:
        with st.form("add_subtask_" + task["id"], clear_on_submit=True):
            subtext = st.text_input("إضافة خطوة فرعية", max_chars=2000)
            if st.form_submit_button("إضافة الخطوة"):
                if subtext.strip():
                    modified = copy.deepcopy(original)
                    modified.setdefault("subtasks", []).append({"id": uid("st_"), "text": subtext.strip(), "done": False})
                    perform(lambda: store.put(token, "tasks", modified, original.get("version", 1)), "أُضيفت الخطوة الفرعية", reopen_task=task["id"], refresh_tasks=True)
    st.markdown("**التعليقات**")
    record_comments(store, token, state, actor, "tasks", original, editable)
    if editable:
        with st.form("task_comment", clear_on_submit=True):
            text = st.text_area("تعليق على المهمة", max_chars=5000)
            if st.form_submit_button("إضافة التعليق") and text.strip():
                modified = copy.deepcopy(original)
                modified.setdefault("comments", []).append({"id": uid("c_"), "text": text.strip(), "authorId": actor["member_id"], "time": now_iso()})
                perform(lambda: store.put(token, "tasks", modified, original.get("version", 1)), "أُضيف التعليق", reopen_task=task["id"], refresh_tasks=True)


@st.dialog("بيانات السجل", width="large")
def edit_directory(store, token, state, actor, collection, original=None):
    draft_key = "directory_new_id_" + collection
    draft_id = st.session_state.setdefault(draft_key, uid()) if original is None else None
    record = copy.deepcopy(original) if original else {"id": draft_id}
    editable = store.can_edit(actor) and (collection == "stakeholders" or actor["role"] in ("admin", "manager"))
    with st.form("directory_" + record["id"]):
        record["name"] = st.text_input("الاسم", record.get("name", ""), max_chars=160)
        if collection == "projects":
            record["desc"] = st.text_area("وصف المشروع", record.get("desc", ""))
        elif collection == "stakeholders":
            default_project = state["projects"][0]["id"] if len(state["projects"]) == 1 else ""
            record["projectId"] = record_picker("المشروع المرتبط", state["projects"], record.get("projectId", default_project))
            record["org"] = st.text_input("الجهة", record.get("org", ""))
            with st.container(key="contact_phone_input"):
                record["phone"] = st.text_input("رقم التواصل", record.get("phone", ""), max_chars=80)
            with st.container(key="contact_email_input"):
                record["email"] = st.text_input("البريد الإلكتروني", record.get("email", ""))
                if record.get("centerName") or record.get("centerEmail"):
                    record["centerEmail"] = st.text_input("بريد المركز الرسمي", record.get("centerEmail", ""), max_chars=300)
            record["notes"] = st.text_area("الملاحظات", record.get("notes", ""))
        else:
            record["title"] = st.text_input("المسمى أو الدور", record.get("title", ""))
        if st.form_submit_button("حفظ البيانات", type="primary", disabled=not editable):
            def save_directory():
                if collection == "stakeholders":
                    display, number = phone_parts(record.get("phone",""))
                    record["phone"] = number or display
                store.put(token, collection, record, original.get("version", 1) if original else None)
                if original is None:
                    st.session_state.pop(draft_key, None)
            perform(save_directory)
    if original and actor["role"] in ("admin", "manager"):
        with st.expander("حذف السجل"):
            protected_library = collection == "projects" and not store.can_manage_library(actor) and any(
                r.get("projectId") == original["id"] for name in ("files", "folders") for r in state.get(name, []))
            if collection == "projects":
                st.caption("تنتقل عناصر المشروع إلى أول مشروع آخر؛ تبقى المهام والملفات والمحادثات محفوظة.")
                if protected_library:
                    st.caption("يرتبط المشروع بمكتبة ملفات؛ حذفه متاح للأدمن وعبدالله فقط.")
            confirmed = st.checkbox("أريد حذف هذا السجل")
            if st.button("تأكيد الحذف", disabled=not confirmed or protected_library):
                perform(lambda: store.remove(token, collection, original["id"], original.get("version", 1)), "حُذف السجل")


@st.fragment
def directory_page(store, token, state, actor, collection):
    title = "المشاريع" if collection == "projects" else "دليل الجهات والأشخاص"
    st.subheader(title)
    editable = store.can_edit(actor) and (collection == "stakeholders" or actor["role"] in ("admin", "manager"))
    if st.button("＋ إضافة " + ("مشروع" if collection == "projects" else "جهة أو شخص"), type="primary", disabled=not editable):
        edit_directory(store, token, state, actor, collection)
    search = st.text_input("بحث في " + title)
    records = [r for r in state[collection] if matches_contact(r,search)]
    if not records:
        st.info("لا توجد سجلات في هذا العرض.")
    records = paged_records(records, key="directory_" + collection,
                           signature=(search, tuple(p["id"] for p in state["projects"])))
    columns = st.columns(2)
    for index, record in enumerate(records):
        with columns[index % 2], st.container(border=True, key="directory_card_" + collection + "_" + record["id"]):
            st.subheader(record["name"])
            if collection == "projects":
                st.write(record.get("desc", ""))
                tasks = [t for t in state["tasks"] if t.get("projectId") == record["id"]]
                done = sum(t.get("status") == "done" for t in tasks)
                st.progress(done / len(tasks) if tasks else 0, text=f"{done} من {len(tasks)} مهام مكتملة")
            else:
                if record.get("projectId"):
                    st.caption(lookup(state["projects"], record["projectId"]))
                st.caption(record.get("org", ""))
                if record.get("phone"):
                    st.markdown(phone_html(record["phone"]),unsafe_allow_html=True)
                    number = phone_parts(record["phone"])[1]
                    if number:
                        call, whatsapp = st.columns(2)
                        call.link_button("اتصال", "tel:" + number, width="stretch")
                        whatsapp.link_button("واتساب", "https://wa.me/" + number[1:], width="stretch")
                for email_label, email_value in contact_emails(record):
                    from html import escape
                    if record.get("centerEmail"):
                        st.caption(email_label)
                    st.markdown('<div class="contact-email" dir="ltr"><bdi dir="ltr">' + escape(email_value) + '</bdi></div>',unsafe_allow_html=True)
                if record.get("notes"):
                    st.write(record["notes"])
            if st.button("عرض وتعديل", key="directory_" + record["id"]):
                edit_directory(store, token, state, actor, collection, record)


@st.dialog("مساحة الملف", width="large")
def edit_file(store, token, state, actor, original):
    from preview_ui import original_preview
    record = copy.deepcopy(original)
    editable = store.can_edit(actor)
    if store.can_delete_files(actor):
        heading, actions = st.columns([4.5, 1.5], vertical_alignment="center")
        heading.subheader(record["title"])
        file_delete_control(store, token, actor, record, slot=actions)
    else:
        st.subheader(record["title"])
    has_original = bool(record.get("blob") or record.get("object"))
    from file_policy import DIRECT_DOWNLOAD_MIN, MAX_PREVIEW_INPUT
    original_size = record.get("object", {}).get("size", record.get("size", 0))
    if has_original and record.get("object") and original_size >= DIRECT_DOWNLOAD_MIN:
        try:
            url = store.file_download_url(token, record["id"])
            st.link_button("تنزيل الملف الأصلي", url, width="stretch")
        except WorkspaceError as exc:
            st.warning(str(exc))
    elif has_original:
        # Store.file_bytes performs its own live authorization on download.
        st.download_button("تنزيل الملف الأصلي", lambda: store.file_bytes(token, record["id"]),
                           file_name=Path(record.get("originalName", record["title"])).name, width="stretch", on_click="ignore")
    if record.get("legacy") and not has_original:
        st.info("هذا المحتوى من النسخة السابقة. النسخة السابقة حفظت نصوصًا وجداول فقط؛ يتوفر هنا المحتوى المحفوظ فيها.")
    modes = (["معاينة الأصل"] if has_original else []) + ["نسخة العمل","التعليقات"]
    mode = st.segmented_control("مساحة الملف",modes,default=modes[0],selection_mode="single",
                                key="file_mode_" + record["id"],width="stretch",label_visibility="collapsed") or modes[0]
    original_bytes = None
    limited_preview = record.get("previewLimited") or original_size > MAX_PREVIEW_INPUT
    if mode == "معاينة الأصل" and limited_preview:
        st.info("الأصل محفوظ كاملًا. نزّله لعرضه بالتطبيق المناسب؛ نسخة العمل متاحة للملاحظات.")
        return
    needs_source = (mode == "معاينة الأصل" and file_kind(record) != "attachment") or (mode == "نسخة العمل" and record.get("type") == "sheet" and
                                             Path(record.get("originalName", "")).suffix.lower() in (".xlsx", ".xlsm"))
    if has_original and needs_source:
        try:
            original_bytes = store.file_bytes(token, record["id"])
        except WorkspaceError as exc:
            st.warning(str(exc))
            return
    if mode == "معاينة الأصل":
        original_preview(original,original_bytes)
    elif mode == "نسخة العمل":
        file_working_copy(store,token,state,actor,original,record,editable,original_bytes)
    else:
        file_comments(store,token,state,actor,original,editable)


def file_working_copy(store,token,state,actor,original,record,editable,original_bytes):
    manage_original = editable and store.can_manage_library(actor)
    title = st.text_input("اسم الملف", record["title"], disabled=not manage_original)
    project = record_picker("مشروع الملف", state["projects"], record.get("projectId"), empty=False, disabled=not manage_original)
    folder = library_folder_picker(state, project, record.get("folderId", ""), disabled=not manage_original,
                                   key="file_folder_" + record["id"] + "_" + project + "_" + str(record.get("version", 1)))
    star = st.checkbox("تمييز الملف", value=bool(record.get("starred")), disabled=not manage_original)
    if manage_original:
        record.update(title=title, projectId=project, folderId=folder, starred=star)
    if record.get("type") == "sheet":
        sheets = copy.deepcopy(file_sheets(record))
        selected = st.selectbox("ورقة العمل", range(len(sheets)), format_func=lambda i: sheets[i]["name"])
        rows = sheets[selected]["rows"] or [[""]]
        width = max(1, max(len(r) for r in rows))
        frame = pd.DataFrame([list(map(str, r)) + [""] * (width - len(r)) for r in rows], columns=[f"عمود {n+1}" for n in range(width)])
        original_excel = bool(original_bytes and Path(original.get("originalName","")).suffix.lower() in (".xlsx",".xlsm"))
        if original_excel:
            from openpyxl.utils import get_column_letter
            frame.columns = [get_column_letter(n+1) for n in range(width)]
            frame.index = range(1,len(frame)+1)
        edited = st.data_editor(frame, hide_index=not original_excel, num_rows="fixed" if original_excel else "dynamic", width="stretch", disabled=not editable, key="file_grid_" + record["id"] + "_" + str(selected))
        sheets[selected]["rows"] = edited.fillna("").astype(str).values.tolist()
        record["sheets"] = sheets
        record.pop("sheetData", None)
        if original_excel:
            from sheet_preview import edited_excel
            st.caption("الصف الأول جزء من البيانات. يمكنك كتابة صيغ Excel مثل =SUM(B2:B8). التصدير يطبّق تغييرات الخلايا مع إبقاء التنسيق والصيغ والأوراق الأخرى؛ الأصل يبقى محفوظًا.")
            st.download_button("تنزيل نسخة التعديلات — Excel", download_data(store, token, lambda: edited_excel(original_bytes, sheets)),
                               Path(title).stem + "_edited.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", on_click="ignore")
        else:
            st.caption("نسخة عمل بالقيم النصية. الأصل يحتفظ بتنسيقه وصيغه، وتُعرض نتائجه في معاينة الأصل.")
            st.download_button("تنزيل الجدول المحرر — Excel", download_data(store, token, lambda: sheet_bytes(sheets)),
                               Path(title).stem + "_edited.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", on_click="ignore")
        if editable and not original_excel:
            new_column = st.text_input("عمود جديد — اختياري", key="new_column_" + record["id"])
            if st.button("إضافة العمود", disabled=not new_column.strip()):
                for index, row in enumerate(sheets[selected]["rows"]):
                    row.append(new_column.strip() if index == 0 else "")
                record["sheets"] = sheets
                perform(lambda: store.put(token, "files", record, original.get("version", 1)), "أُضيف العمود")
    else:
        if record.get("type") in ("pdf", "attachment", "image"):
            st.caption("الملف الأصلي محفوظ كما رُفع. المساحة التالية لكتابة ملخص أو ملاحظات مرتبطة به.")
        elif record.get("blob") or record.get("object"):
            st.caption("تحرير النص وتصديره ينشئ مستندًا مبسطًا. الملف الأصلي يحتفظ بتنسيقه ومحتواه الكامل.")
        text = st.text_area("محتوى المستند" if record.get("type") not in ("pdf", "attachment", "image") else "ملخص الملف وملاحظاته", value=file_text(record), height=330, disabled=not editable, key="file_text_" + record["id"])
        record["text"] = text
        record.pop("content", None)
        st.download_button("تنزيل المحتوى — Word", download_data(store, token, lambda: docx_bytes(Path(title).stem, text)), Path(title).stem + "_edited.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", on_click="ignore")
    if st.button("حفظ تعديلات الملف", type="primary", disabled=not editable, width="stretch"):
        if not title.strip():
            st.error("اسم الملف مطلوب.")
        else:
            perform(lambda: store.put(token, "files", record, original.get("version", 1)), "حُفظت تعديلات الملف")


def file_comments(store,token,state,actor,original,editable):
    st.markdown("**تعليقات الفريق**")
    record_comments(store, token, state, actor, "files", original, editable)
    if editable:
        with st.form("file_comment", clear_on_submit=True):
            text = st.text_area("تعليق على الملف", max_chars=5000)
            if st.form_submit_button("إرسال تعليق الملف") and text.strip():
                updated = copy.deepcopy(original)
                updated.setdefault("comments", []).append({"id": uid(), "text": text.strip(), "authorId": actor["member_id"], "time": now_iso()})
                perform(lambda: store.put(token, "files", updated, original.get("version", 1)), "أُضيف التعليق", reopen_record=("files", original["id"]))
@st.dialog("التحكم بالدردشات", width="large")
def clear_chat_dialog(store, token, state, revision):
    selected = st.selectbox("نطاق الحذف", [""] + [p["id"] for p in state["projects"]], format_func=lambda v: lookup(state["projects"], v, "جميع الدردشات"))
    count = sum(not selected or m.get("projectId") == selected for m in state["messages"])
    st.warning(f"سيتم حذف {count} رسالة من المساحة الحالية. النسخ اليومية السابقة قد تحتوي على الرسائل القديمة.")
    confirm = st.checkbox("أؤكد حذف الرسائل ضمن النطاق المختار")
    if st.button("حذف الدردشات المحددة", type="primary", disabled=not confirm or count == 0):
        perform(lambda: store.clear_chat(token, selected or None, revision), "حُذفت الدردشات المحددة")


@st.fragment(run_every="20s")
def chat_page(store, token, project_id="", initial_context=None):
    try:
        state, revision, actor = initial_context.pop() if initial_context else store.context(token)
    except Forbidden:
        st.rerun()
    a, b = st.columns([5, 1.4])
    a.subheader("دردشات الفريق")
    if actor["role"] in ("admin", "manager") and b.button("إدارة الحذف", width="stretch"):
        clear_chat_dialog(store, token, state, revision)
    options = [""] + [p["id"] for p in state["projects"]]
    project = st.selectbox("قناة الدردشة", options, index=options.index(project_id) if project_id in options else 0, format_func=lambda v: lookup(state["projects"], v, "كل القنوات"), key="chat_channel_" + project_id)
    st.caption("تتحدث الرسائل تلقائيًا كل 20 ثانية. يمكنك تحويل أي رسالة إلى مهمة.")
    messages = [m for m in state["messages"] if not project or m.get("projectId") == project]
    older = max(0, len(messages) - 100)
    show_all = st.checkbox(f"عرض الرسائل الأقدم أيضًا ({older})") if older else False
    with st.container(height=480):
        if not messages:
            st.info("ابدأ أول رسالة للفريق.")
        for message in messages if show_all else messages[-100:]:
            with st.chat_message("assistant" if message.get("authorId") != actor["member_id"] else "user", avatar="☀️"):
                st.caption(lookup(state["members"], message.get("authorId")) + " · " + lookup(state["projects"], message.get("projectId")) + " · " + str(message.get("time", "")))
                st.text(message["text"])
                attached = next((f for f in state["files"] if f["id"] == message.get("fileId")), None)
                if attached and st.button("📎 " + attached["title"], key="chatfile_" + message["id"]):
                    edit_file(store, token, state, actor, attached)
                buttons = st.columns([1, 1, 3])
                if buttons[0].button("تحويل لمهمة", key="convert_" + message["id"], disabled=not store.can_edit(actor)):
                    task = {"id": uid("t_"), "title": message["text"][:1000], "projectId": message.get("projectId") or state["projects"][0]["id"],
                            "assigneeId": actor["member_id"], "status": "todo", "priority": "medium", "dueDate": today_iso(),
                            "estimatedMinutes": 30, "notes": "من رسالة الفريق: " + message["text"], "subtasks": [], "comments": [], "attachedFileId": message.get("fileId", "")}
                    perform(lambda: store.put(token, "tasks", task), "تحولت الرسالة إلى مهمة")
                can_delete = actor["role"] in ("admin", "manager") or actor["role"] in ("member", "file_manager") and message.get("authorId") == actor["member_id"]
                if can_delete:
                    with buttons[1].popover("حذف"):
                        st.write("حذف هذه الرسالة؟")
                        if st.button("نعم، احذف", key="delete_msg_" + message["id"]):
                            perform(lambda m=message: store.remove(token, "messages", m["id"], m.get("version", 1)), "حُذفت الرسالة")
    if store.can_edit(actor):
        with st.form("send_chat", clear_on_submit=True):
            target = record_picker("إرسال إلى مشروع", state["projects"], project or state["projects"][0]["id"], empty=False)
            text = st.text_area("رسالة للفريق", max_chars=20000, height=80)
            attachment = record_picker("إرفاق ملف من المنصة", state["files"])
            if st.form_submit_button("إرسال الرسالة", type="primary"):
                perform(lambda: store.put(token, "messages", {"id": uid("m_"), "text": text.strip(), "projectId": target, "fileId": attachment}), "أُرسلت الرسالة")


def members_page(store, token, state, actor):
    st.subheader("الأعضاء والصلاحيات")
    accounts = store.list_users(token)
    rows = [{"الاسم": u["name"], "اسم المستخدم": u["username"], "الدور": ROLES[u["role"]],
             "الحالة": "مفعل" if u["active"] else "موقوف", "تعديل المساعد": "مسموح" if u["role"] == "agent" and u["agent_edit"] else "—"} for u in accounts]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    with st.expander("＋ إنشاء حساب عضو أو مساعد", expanded=not any(u["role"] == "agent" for u in accounts)):
        with st.form("create_account", clear_on_submit=True):
            a, b = st.columns(2)
            name = a.text_input("اسم العرض للحساب")
            username = b.text_input("اسم المستخدم الجديد", help="إنجليزي، مثل team.assistant. لا توجد حسابات جاهزة بكلمات مرور افتراضية.")
            role = enum_picker("صلاحية الحساب", ROLES, "member")
            linked = {u["member_id"] for u in accounts}
            available = [m for m in state["members"] if m["id"] not in linked]
            profile = record_picker("ربط بعضو من ملف أمس — اختياري", available)
            agent_edit = st.checkbox("السماح لحساب المساعد بتعديل المهام والملفات والتسليم وإرسال الرسائل", value=False)
            password = st.text_input("كلمة مرور الحساب الجديد", type="password")
            again = st.text_input("تأكيد كلمة مرور الحساب الجديد", type="password")
            if st.form_submit_button("إنشاء الحساب", type="primary"):
                if password != again:
                    st.error("كلمتا المرور غير متطابقتين.")
                else:
                    perform(lambda: store.create_user(token, username, name, password, role, profile, agent_edit), "أُنشئ الحساب ويمكنه تسجيل الدخول")
    st.markdown("**تعديل حساب أو إيقافه**")
    chosen = st.selectbox("الحساب المطلوب", accounts, format_func=lambda u: f"{u['name']} · {u['username']}")
    with st.form("edit_account_" + chosen["id"], clear_on_submit=False):
        role = enum_picker("الدور بعد التعديل", ROLES, chosen["role"])
        active = st.checkbox("الحساب مفعل", value=chosen["active"])
        edit_allowed = st.checkbox("السماح للمساعد بالتعديل", value=chosen["agent_edit"])
        password = st.text_input("كلمة مرور بديلة — اتركها فارغة للإبقاء على الحالية", type="password")
        st.caption("حفظ هذا التعديل يلغي جلسات الحساب على جميع الأجهزة؛ يسجل دخوله مجددًا بالبيانات الجديدة.")
        if st.form_submit_button("حفظ صلاحيات الحساب", type="primary"):
            perform(lambda: store.update_user(token, chosen["id"], role, active, edit_allowed, password), "حُدّث الحساب وأُلغيت جلساته القديمة")
    with st.expander("ملفات الأعضاء المستوردة من النسخة السابقة"):
        st.caption("ملف العضو يربط المهام باسمه. حساب الدخول يُنشأ من النموذج أعلاه، ولا يُنشأ تلقائيًا من ملف مستورد.")
        if st.button("إضافة ملف عضو بدون حساب"):
            edit_directory(store, token, state, actor, "members")
        for profile in state["members"]:
            if st.button(profile["name"] + " · " + str(profile.get("title", "")), key="profile_" + profile["id"]):
                edit_directory(store, token, state, actor, "members", profile)


def activity_page(store, token):
    st.subheader("سجل النشاط")
    st.caption("تسجيل الدخول والتعديلات والحذف والاستعادة، بما فيها إجراءات المساعد. لا يُحفظ نص الرسائل المحذوفة في هذا السجل.")
    records = store.activity(token)
    if records:
        frame = pd.DataFrame(records).drop(columns="id").rename(columns={"at": "الوقت", "actor": "المنفذ", "action": "الإجراء", "detail": "التفاصيل"})
        st.dataframe(frame, hide_index=True, width="stretch")


