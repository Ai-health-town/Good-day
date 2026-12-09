"""Presentation for the executive display. Only aggregate snapshots are rendered."""
from __future__ import annotations

import html
from datetime import datetime


CSS = """
<style>
[data-testid=stSidebar],[data-testid=stExpandSidebarButton],header[data-testid=stHeader]{display:none!important;}
.stMainBlockContainer{max-width:1920px!important;padding:1.3rem 2.1rem!important;}
.gday-exec{--ex-ink:#182735;--ex-muted:#667887;--ex-line:#dde6e8;--ex-mint:#087e77;direction:rtl;color:var(--ex-ink);font-family:'IBM Plex Sans Arabic',sans-serif;max-width:1840px;margin:auto;}
.gday-exec *{box-sizing:border-box;}
.ex-top{display:flex;align-items:center;justify-content:space-between;gap:1.5rem;margin-bottom:1.4rem;}
.ex-brand{display:flex;gap:.8rem;align-items:center;}.ex-logo{height:48px;width:48px;display:grid;place-items:center;border-radius:14px;background:linear-gradient(130deg,#31c8ac,#0a817c);font-size:25px;font-weight:700;color:white;}
.ex-brand b{font-size:24px;letter-spacing:-1px;}.ex-logo,.ex-brand b,.ex-brand small{direction:ltr;}.ex-brand small{display:block;font-size:14px;color:var(--ex-muted);letter-spacing:.8px;}
.ex-tools{display:flex;align-items:center;gap:.6rem;}.ex-tool{border:1px solid var(--ex-line);background:white;color:#315252;padding:.5rem .9rem;border-radius:10px;font-family:inherit;font-size:14px;cursor:pointer;}.ex-tool:hover{border-color:#078b7a;}.ex-tool:focus-visible{outline:3px solid #20b99f;outline-offset:2px;}
.ex-clock{font-size:14px;color:#597076;text-align:left;}.ex-clock strong{display:block;font-size:21px;color:#203c42;font-variant-numeric:tabular-nums;}
.ex-hero{display:flex;justify-content:space-between;align-items:center;gap:2rem;padding:1.6rem 2rem;border-radius:22px;background:linear-gradient(120deg,#251d33,#193e43 75%,#15534b);color:white;position:relative;overflow:hidden;}
.ex-hero:after{content:'';position:absolute;width:380px;height:380px;border:1px solid #ffffff14;border-radius:50%;left:4%;top:-270px;pointer-events:none;}
.ex-hero h1{font-size:clamp(26px,2.5vw,40px)!important;color:white;margin:0 0 .5rem!important;line-height:1.5;}.ex-hero p{font-size:16px;margin:0;color:#c0d9d8;max-width:62rem;}.ex-kicker{display:block;color:#6ed4bf;font-size:13px;font-weight:600;margin-bottom:.4rem;letter-spacing:1px;}
.ex-live{white-space:nowrap;border:1px solid #ffffff28;background:#ffffff0b;border-radius:20px;padding:.4rem .8rem;color:#b4edda;font-size:14px;}.ex-live:before{content:'';display:inline-block;width:7px;height:7px;border-radius:50%;background:#52d4ad;margin-left:.5rem;}.ex-live[data-stale=true]{color:#ffe0a5;}.ex-live[data-stale=true]:before{background:#eebf72;}
.ex-kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:1rem;margin:1.1rem 0;}.ex-kpi{border:1px solid var(--ex-line);border-radius:17px;padding:1.1rem 1.4rem;background:white;position:relative;overflow:hidden;}.ex-kpi:after{content:'';position:absolute;right:0;top:1.4rem;width:4px;height:30px;background:#12a493;border-radius:4px;}.ex-kpi.warn:after{background:#c38a37;}
.ex-kpi-label{font-size:15px;color:#5a707d;}.ex-number{display:block;direction:ltr;text-align:right;font-size:clamp(32px,3vw,47px);font-weight:700;line-height:1.5;font-variant-numeric:tabular-nums;}.ex-kpi-note{font-size:14px;color:#7c8b95;}
.ex-grid{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(0,1fr);gap:1.1rem;}.ex-panel{border:1px solid var(--ex-line);border-radius:18px;background:white;padding:1.25rem 1.4rem;}.ex-panel h2{font-size:19px!important;margin:0 0 .9rem!important;}.ex-panel .sub{font-size:14px;color:#82909a;margin-top:-.6rem;margin-bottom:1rem;}
.ex-project{margin:1rem 0 1.2rem;}.ex-project-head{display:flex;justify-content:space-between;gap:1rem;align-items:center;font-size:16px;font-weight:600;}.ex-project-head b{font-size:20px;color:#087e77;}.ex-track{height:9px;background:#edf2f3;border-radius:10px;margin:.65rem 0;overflow:hidden;}.ex-fill{height:100%;background:linear-gradient(90deg,#1bb89d,#087e77);border-radius:10px;transition:width .5s;}.ex-project-note{display:flex;justify-content:space-between;font-size:14px;color:#7a8992;}.ex-project-note .late{color:#b07b2f;}
.ex-status{display:flex;align-items:center;gap:1.5rem;flex-wrap:wrap;}.ex-donut{position:relative;width:150px;height:150px;flex:none;border-radius:50%;display:grid;place-items:center;}.ex-donut:before{content:'';position:absolute;inset:17px;background:white;border-radius:50%;}.ex-donut b{position:relative;font-size:27px;direction:ltr;}.ex-legend{flex:1;min-width:135px;}.ex-legend-item{display:flex;align-items:center;gap:.6rem;font-size:14px;margin:.65rem 0;}.ex-swatch{width:9px;height:9px;border-radius:3px;}.ex-legend-item b{margin-right:auto;font-size:16px;}
.ex-week{margin-top:1rem;}.ex-bars{display:flex;gap:.8rem;align-items:flex-end;height:125px;direction:ltr;}.ex-bar-col{flex:1;display:flex;flex-direction:column;justify-content:flex-end;align-items:center;gap:5px;height:100%;font-size:13px;color:#70868e;}.ex-bar{width:70%;max-width:40px;background:linear-gradient(#25bfa6,#0a7c75);border-radius:5px 5px 0 0;min-height:2px;}.ex-bar-col strong{font-size:14px;color:#244a4d;}.ex-empty{padding:1.2rem;text-align:center;color:#7a8d95;font-size:15px;background:#f6f9f9;border-radius:12px;}
.ex-slide[hidden]{display:none!important;}.ex-extra-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:1rem;}.ex-manual{font-size:13px;color:#8b7b63;}.ex-source{font-size:14px;color:#6e858c;overflow-wrap:anywhere;}.ex-updates{line-height:2;font-size:18px;color:#34535b;white-space:pre-wrap;}.ex-upcoming{padding:.7rem 0;border-bottom:1px solid #edf1f2;font-size:16px;}.ex-upcoming:last-child{border:0;}.ex-upcoming small{display:block;font-size:14px;color:#82929a;}
.ex-bottom{display:flex;justify-content:space-between;align-items:center;gap:1rem;margin-top:1rem;padding:.5rem .2rem;font-size:14px;color:#7b8d96;}.ex-pager{display:flex;align-items:center;gap:.6rem;}.ex-page-label{font-size:14px;color:#52717a;}
.ex-pager[hidden]{display:none!important;}
@media(min-width:1600px){.ex-panel{padding:1.5rem 1.8rem;}.ex-project{margin:1.3rem 0 1.6rem;}.ex-donut{width:170px;height:170px;}.ex-hero{padding:2rem 2.3rem;}}
@media(min-width:1001px) and (max-height:1000px){.stMainBlockContainer{padding:.65rem 2.1rem!important;}.ex-top{margin-bottom:.7rem;}.ex-hero{padding:1rem 1.6rem;}.ex-hero h1{font-size:30px!important;margin-bottom:.25rem!important;}.ex-kpis{margin:.8rem 0;gap:.8rem;}.ex-kpi{padding:.7rem 1.2rem;}.ex-number{font-size:36px;line-height:1.35;}.ex-panel{padding:.9rem 1.3rem;}.ex-panel h2{margin-bottom:.6rem!important;}.ex-project{margin:.6rem 0 .8rem;}.ex-track{margin:.45rem 0;}.ex-donut{height:120px;width:120px;}.ex-week{margin-top:.8rem;}.ex-bars{height:90px;}.ex-empty{padding:.8rem;}.ex-bottom{margin-top:.65rem;}}
@media(max-width:1000px){.ex-grid{grid-template-columns:1fr;}.ex-kpis{grid-template-columns:repeat(2,1fr);}.ex-extra-grid{grid-template-columns:repeat(2,1fr);}.ex-top{flex-wrap:wrap;}.ex-hero{padding:1.4rem;}.ex-clock{display:none;}}
@media(max-width:620px){.stMainBlockContainer{padding:1rem!important;}.ex-kpis{gap:.6rem;}.ex-kpi{padding:1rem;}.ex-hero{display:block;}.ex-live{display:inline-block;margin-top:1rem;}.ex-brand small{font-size:13px;}.ex-tools{width:100%;}.ex-extra-grid{grid-template-columns:1fr;}.ex-bottom{align-items:flex-start;flex-direction:column;}}
</style>
"""

SCRIPT = """
<script>
(() => {
  // Fragment replacement can briefly retain the previous display in the DOM.
  // Bind controls to the HTML component executing this script, not a sibling.
  const root = document.currentScript?.parentElement?.querySelector('#gday-executive-display');
  if (!root) return;
  const slides = [...root.querySelectorAll('.ex-slide')];
  const playback = window.gdayExecutivePlayback || {index:0, paused:false, since:Date.now()};
  window.gdayExecutivePlayback = playback;
  const pause = root.querySelector('[data-ex-pause]');
  const label = root.querySelector('[data-ex-page]');
  const live = root.querySelector('[data-ex-live]');
  const paint = () => {
    playback.index = playback.index % slides.length;
    slides.forEach((slide, index) => { slide.hidden = index !== playback.index; });
    label.textContent = `${playback.index + 1} / ${slides.length}`;
    pause.textContent = playback.paused ? 'تشغيل التنقل' : 'إيقاف التنقل';
    pause.setAttribute('aria-pressed', String(playback.paused));
  };
  const step = (direction) => {
    playback.index = (playback.index + direction + slides.length) % slides.length;
    playback.since = Date.now(); paint();
  };
  root.querySelector('[data-ex-next]').onclick = () => step(1);
  root.querySelector('[data-ex-prev]').onclick = () => step(-1);
  pause.onclick = () => {playback.paused = !playback.paused; playback.since = Date.now(); paint();};
  const fullscreen = root.querySelector('[data-ex-fullscreen]');
  let screenDocument = document;
  // Community Cloud hosts the app in a same-origin frame. Expand the full
  // host page so browser chrome and the frame both follow the same session.
  try {if (window.parent.document.fullscreenEnabled) screenDocument = window.parent.document;} catch (_) {}
  fullscreen.onclick = async () => {
    try {
      if (screenDocument.fullscreenElement) await screenDocument.exitFullscreen();
      else await screenDocument.documentElement.requestFullscreen();
      fullscreen.textContent = screenDocument.fullscreenElement ? 'إنهاء ملء الشاشة' : 'ملء الشاشة';
      fullscreen.removeAttribute('title');
    } catch (_) {fullscreen.title = 'المتصفح لا يسمح بملء الشاشة حاليًا';}
  };
  const clock = new Intl.DateTimeFormat('ar-SA',{timeZone:'Asia/Riyadh',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:true});
  const calendar = new Intl.DateTimeFormat('ar-SA',{timeZone:'Asia/Riyadh',calendar:'gregory',weekday:'long',day:'numeric',month:'long',year:'numeric'});
  const tick = () => {
    const now = new Date();
    root.querySelector('[data-ex-clock]').textContent = clock.format(now);
    root.querySelector('[data-ex-date]').textContent = calendar.format(now);
    const stale = now.getTime() - Date.parse(root.dataset.checkedAt) > 90000;
    live.dataset.stale = String(stale);
    live.textContent = stale ? 'بانتظار تحديث البيانات' : 'مباشر · تحديث كل ٣٠ ثانية';
    if (slides.length > 1 && !playback.paused && now.getTime() - playback.since >= Number(root.dataset.rotation) * 1000) step(1);
  };
  paint(); tick();
  if (slides.length < 2) root.querySelector('[data-ex-paging]').hidden = true;
  const timer = setInterval(() => {if (!root.isConnected) clearInterval(timer); else tick();},1000);
})();
</script>
"""


def esc(value):
    return html.escape(str("" if value is None else value), quote=True)


def number(value):
    if value is None:
        return "—"
    return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.1f}"


def kpi(label, value, note="", warning=False):
    return f'<article class="ex-kpi{" warn" if warning else ""}"><span class="ex-kpi-label">{esc(label)}</span><strong class="ex-number">{esc(value)}</strong><span class="ex-kpi-note">{esc(note)}</span></article>'


def project_panel(snapshot):
    rows = []
    for project in snapshot["projects"]:
        percent = project["percent"]
        rows.append(f'<div class="ex-project"><div class="ex-project-head"><span>{esc(project["name"])}</span><b>{number(percent)}{"%" if percent is not None else ""}</b></div>'
                    f'<div class="ex-track" role="img" aria-label="{esc(project["name"])}: {number(percent)} بالمئة"><div class="ex-fill" style="width:{percent or 0}%"></div></div>'
                    f'<div class="ex-project-note"><span>{project["done"]} من {project["total"]} مهمة مكتملة</span><span class="late">{str(project["overdue"]) + " متأخرة" if project["overdue"] else ""}</span></div></div>')
    return '<section class="ex-panel"><h2>تقدم المشاريع</h2>' + ("".join(rows) or '<div class="ex-empty">لا توجد مشاريع في نطاق العرض</div>') + '</section>'


def status_panel(snapshot):
    colors = {"todo":"#c9d4dc", "in_progress":"#3199b0", "waiting_stakeholder":"#d6ad62", "done":"#0a9480"}
    segments, position, legend = [], 0, []
    for status in snapshot["statuses"]:
        color = colors[status["key"]]
        end = position + status["count"] / max(1, snapshot["total"]) * 100
        if end > position: segments.append(f'{color} {position:.3f}% {end:.3f}%')
        position = end
        legend.append(f'<div class="ex-legend-item"><span class="ex-swatch" style="background:{color}"></span>{esc(status["label"])}<b>{status["count"]}</b></div>')
    gradient = 'conic-gradient(' + ','.join(segments) + ')' if segments else '#edf2f3'
    return f'<section class="ex-panel"><h2>حالة التنفيذ</h2><div class="ex-status"><div class="ex-donut" style="background:{gradient}" role="img" aria-label="إجمالي المهام {snapshot["total"]}"><b>{snapshot["total"]}</b></div><div class="ex-legend">{"".join(legend)}</div></div></section>'


def weekly_panel(snapshot):
    maximum = max((day["count"] for day in snapshot["weekly"]), default=0)
    bars = ''.join(f'<div class="ex-bar-col"><strong>{day["count"]}</strong><div class="ex-bar" style="height:{day["count"] / max(1, maximum) * 80:.2f}%"></div><span>{esc(day["date"][5:])}</span></div>' for day in snapshot["weekly"])
    content = f'<div class="ex-bars">{bars}</div>' if maximum else '<div class="ex-empty">لا توجد مهام بتاريخ إكمال مسجّل خلال آخر سبعة أيام</div>'
    return '<section class="ex-panel ex-week"><h2>الإنجاز خلال سبعة أيام</h2><div class="sub">بحسب تاريخ الإكمال المسجّل</div>' + content + '</section>'


def metric_panel(metric):
    target = metric.get("target")
    progress = min(100, max(0, metric["value"] / target * 100)) if target else 0
    track = f'<div class="ex-track"><div class="ex-fill" style="width:{progress:.2f}%"></div></div><div class="ex-source">المستهدف: {number(target)} {esc(metric["unit"])}</div>' if target else ''
    return f'<article class="ex-panel"><span class="ex-manual">مؤشر مضاف · تحديث يدوي</span><h2>{esc(metric["label"])}</h2><strong class="ex-number">{number(metric["value"])} <small>{esc(metric["unit"])}</small></strong>{track}<p class="ex-source">{esc(metric.get("source"))}</p><div class="ex-manual">آخر تحديث: {esc(metric.get("updatedAt", "")[:16].replace("T", " "))}</div></article>'


def display_html(snapshot):
    selected = set(snapshot["sections"])
    panels = []
    if "projects" in selected: panels.append(project_panel(snapshot))
    if "statuses" in selected: panels.append(status_panel(snapshot))
    overview = '<div class="ex-grid">' + ''.join(panels) + '</div>' if panels else ''
    if "weekly" in selected: overview += weekly_panel(snapshot)
    slides = [overview] if overview else []
    if "metrics" in selected:
        for index in range(0, len(snapshot["metrics"]), 6):
            slides.append('<div class="ex-extra-grid">' + ''.join(metric_panel(m) for m in snapshot["metrics"][index:index+6]) + '</div>')
    if "updates" in selected and snapshot["updates"].strip():
        slides.append('<section class="ex-panel"><h2>المستجدات القيادية</h2><div class="ex-updates">' + esc(snapshot["updates"]) + '</div></section>')
    if "upcoming" in selected and snapshot["upcoming"]:
        tasks = ''.join(f'<article class="ex-upcoming">{esc(t["title"])}<small>{esc(t["dueDate"] or "دون موعد")} · {esc(t["dueTime"])} · {esc(t["status"])}</small></article>' for t in snapshot["upcoming"])
        slides.append('<section class="ex-panel"><h2>الأولويات القادمة</h2>' + tasks + '</section>')
    if not slides:
        slides = ['<div class="ex-empty">لا توجد أقسام إضافية مختارة للعرض</div>']
    percent = number(snapshot["percent"]) + ('%' if snapshot["percent"] is not None else '')
    daily = number(snapshot["todayPercent"]) + ('%' if snapshot["todayPercent"] is not None else '')
    kpis = (kpi('إنجاز جميع المهام', percent, f'{snapshot["done"]} من {snapshot["total"]} مهمة')
            + kpi('المهام المكتملة', snapshot['done'], f'في {len(snapshot["projects"])} مشروع')
            + kpi('مهام متأخرة', snapshot['overdue'], f'{snapshot["waiting"]} بانتظار رد', bool(snapshot['overdue']))
            + kpi('إنجاز اليوم', daily, f'{snapshot["todayDone"]} من {snapshot["todayTotal"]} مستحقة اليوم' if snapshot['todayTotal'] else 'لا توجد مهام مستحقة اليوم'))
    checked = datetime.fromisoformat(snapshot["checkedAt"]).strftime('%H:%M:%S')
    deck = ''.join(f'<div class="ex-slide" {"hidden" if index else ""}>{slide}</div>' for index, slide in enumerate(slides))
    return CSS + f'''
<main class="gday-exec" id="gday-executive-display" data-checked-at="{esc(snapshot['checkedAt'])}" data-rotation="{snapshot['rotationSeconds']}">
  <header class="ex-top"><div class="ex-brand"><div class="ex-logo">G’</div><div><b>G’day</b><small>EXECUTIVE OBSERVATORY</small></div></div>
    <div class="ex-clock"><strong data-ex-clock></strong><span data-ex-date></span></div>
    <div class="ex-tools"><button class="ex-tool" data-ex-fullscreen>ملء الشاشة</button></div></header>
  <section class="ex-hero"><div><span class="ex-kicker">نظرة القيادة</span><h1>{esc(snapshot['title'])}</h1><p>{esc(snapshot['subtitle'])}</p></div><span class="ex-live" data-ex-live>مباشر · تحديث كل ٣٠ ثانية</span></section>
  <section class="ex-kpis">{kpis}</section>
  <section aria-label="محتوى الشاشة التنفيذية">{deck}</section>
  <div class="ex-bottom" role="contentinfo"><span>للقراءة فقط · آخر مزامنة {checked} بتوقيت الرياض</span><div class="ex-pager" data-ex-paging><button class="ex-tool" data-ex-prev>السابق</button><span class="ex-page-label" data-ex-page></span><button class="ex-tool" data-ex-next>التالي</button><button class="ex-tool" data-ex-pause>إيقاف التنقل</button></div></div>
</main>''' + SCRIPT
