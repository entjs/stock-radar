"""웹 대시보드:  streamlit run dashboard.py

API 키가 없으면(= 공개 사이트) 읽기 전용으로 동작합니다.
GitHub Actions 가 30분마다 모은 데이터(DATA_URL)를 받아와 보여 주고, 5분마다 새로고침합니다.
"""
import html
import os
import tempfile
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import altair as alt
import pandas as pd
import streamlit as st

import config
import db
import detector
import main as radar

PUBLIC = not config.NAVER_CLIENT_ID  # 키가 없으면 수집 버튼을 숨긴 공개용 화면
KST = timezone(timedelta(hours=9))   # 클라우드 서버는 UTC 라서 한국 시간을 직접 씁니다

st.set_page_config(page_title="주식 트래픽 레이더", page_icon="📡", layout="wide",
                   initial_sidebar_state="collapsed" if PUBLIC else "expanded")

# ---------- 스타일 ----------
st.markdown("""
<style>
@import url("https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css");
:root {
  --bg: #f2f4f6; --card: #ffffff; --line: #e5e8eb; --text: #191f28; --sub: #6b7684; --muted: #8b95a1;
  --blue: #3182f6; --blue-soft: #e8f3ff; --red: #f04452; --red-soft: #ffeeee; --green: #03b26c;
}
html, body, [class*="css"], .stApp, button, input, textarea { font-family: "Pretendard Variable", Pretendard, -apple-system, sans-serif !important; }
.stApp { background: var(--bg); }
.block-container { max-width: 1200px; padding-top: 2.2rem; padding-bottom: 4rem; }
[data-testid="stAppDeployButton"], footer { display: none !important; }
header[data-testid="stHeader"] { background: transparent; }
[class*="st-key-card-"] {
  background: var(--card); border: 1px solid var(--line); border-radius: 18px; padding: 20px 22px 14px;
}

.top { display: flex; justify-content: space-between; align-items: flex-end; gap: 12px; flex-wrap: wrap; margin-bottom: 18px; }
.top h1 { font-size: 26px; font-weight: 800; color: var(--text); margin: 0; padding: 0; letter-spacing: -0.5px; }
.top .desc { color: var(--sub); font-size: 14px; margin-top: 4px; }
.live { display: inline-flex; align-items: center; gap: 8px; background: var(--card); border: 1px solid var(--line);
        border-radius: 999px; padding: 7px 14px; font-size: 13px; color: var(--sub); }
.live .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--green); box-shadow: 0 0 0 4px rgba(3,178,108,.15); }
.live b { color: var(--text); font-weight: 600; }
.warn { background: var(--red-soft); color: var(--red); border-radius: 12px; padding: 10px 14px; font-size: 14px; margin-bottom: 14px; }

.stock-head { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; margin: 6px 0 14px; }
.stock-head .name { font-size: 22px; font-weight: 700; color: var(--text); }
.stock-head .code { font-size: 14px; color: var(--muted); }
.chip { display: inline-block; font-size: 12px; color: var(--sub); background: var(--card); border: 1px solid var(--line);
        border-radius: 999px; padding: 2px 10px; margin-right: 4px; }

.kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 16px; }
@media (max-width: 900px) { .kpis { grid-template-columns: repeat(2, 1fr); } }
.kpi { background: var(--card); border: 1px solid var(--line); border-radius: 18px; padding: 18px 20px; }
.kpi .label { font-size: 13px; color: var(--sub); }
.kpi .value { font-size: 28px; font-weight: 700; color: var(--text); margin-top: 6px; letter-spacing: -0.5px; }
.kpi .value small { font-size: 15px; font-weight: 500; color: var(--sub); margin-left: 2px; }
.kpi .delta { font-size: 13px; margin-top: 4px; color: var(--muted); }
.kpi .up { color: var(--red); font-weight: 600; }
.kpi .down { color: var(--blue); font-weight: 600; }

.card-title { font-size: 17px; font-weight: 700; color: var(--text); margin-bottom: 2px; }
.card-sub { font-size: 13px; color: var(--muted); margin-bottom: 8px; }

.list a.item { display: block; text-decoration: none !important; padding: 13px 4px; border-bottom: 1px solid var(--line); }
.list a.item:last-child { border-bottom: none; }
.list a.item:hover .t { color: var(--blue); }
.list .t { font-size: 15px; font-weight: 500; color: var(--text); line-height: 1.45; }
.list .m { font-size: 12.5px; color: var(--muted); margin-top: 4px; }
.badge { display: inline-block; font-size: 11.5px; font-weight: 600; border-radius: 6px; padding: 2px 7px; margin-right: 6px; vertical-align: 1px; }
.badge.biz { color: var(--red); background: var(--red-soft); }
.badge.info { color: var(--blue); background: var(--blue-soft); }
.empty { color: var(--muted); font-size: 14px; padding: 18px 4px; }

.st-key-theme-toggle { margin-bottom: -6px; }
.st-key-theme-toggle button { border-radius: 999px; padding: 4px 14px; min-height: 0; font-size: 13px;
  background: var(--card); color: var(--sub); border: 1px solid var(--line); }
.st-key-theme-toggle button:hover { color: var(--blue); border-color: var(--blue); }
[role="tab"] { font-size: 15px; font-weight: 600; }
</style>
""", unsafe_allow_html=True)


# ---------- 다크 모드 (방문자별, 주소의 ?theme=dark 로 기억) ----------
DARK = st.query_params.get("theme") == "dark"
if DARK:
    st.markdown("""
<style>
:root {
  --bg: #101113; --card: #1b1d22; --line: #2c2f36; --text: #eceef1; --sub: #a3abb6; --muted: #7d8592;
  --blue: #5b9dff; --blue-soft: #1b2b45; --red: #ff6b76; --red-soft: #3a1f23; --green: #2fcf8c;
}
.stApp, [data-testid="stSidebar"], [data-testid="stSidebarContent"] { background: var(--bg) !important; color: var(--text); }
.stApp p, .stApp label, .stApp h1, .stApp h2, .stApp h3, .stApp span { color: inherit; }
.stMarkdown, [data-testid="stWidgetLabel"] { color: var(--text) !important; }
header[data-testid="stHeader"] button, header[data-testid="stHeader"] svg,
[data-testid="stSidebarCollapsedControl"] svg { color: var(--sub) !important; fill: var(--sub); }
[role="tab"] { color: var(--sub) !important; }
[role="tab"][aria-selected="true"] { color: var(--blue) !important; }
.stButton button, [data-testid="stButtonGroup"] button, [data-testid="stFormSubmitButton"] button {
  background: var(--card) !important; color: var(--sub) !important; border-color: var(--line) !important;
}
[data-testid="stButtonGroup"] button[aria-checked="true"] { background: var(--blue-soft) !important;
  color: var(--blue) !important; border-color: var(--blue) !important; }
.stButton button[kind="primary"] { background: var(--blue) !important; color: #fff !important; border: none !important; }
[data-testid="stForm"] { border-color: var(--line) !important; }
input, textarea { background: var(--card) !important; color: var(--text) !important; }
[data-testid="stAlert"] { background: var(--card) !important; color: var(--text) !important; }
</style>
""", unsafe_allow_html=True)

with st.container(key="theme-toggle"):
    if st.button("☀️ 라이트 모드" if DARK else "🌙 다크 모드", key="theme_btn"):
        st.query_params["theme"] = "light" if DARK else "dark"
        st.rerun()

# ---------- 데이터 준비 ----------
@st.cache_data(ttl=300, show_spinner=False)
def download_db(url):
    with urllib.request.urlopen(url, timeout=30) as r:
        return r.read()


if PUBLIC:
    if not config.DATA_URL:
        st.error("데이터 주소(DATA_URL)가 설정되지 않았습니다.")
        st.stop()
    try:
        data = download_db(config.DATA_URL)
    except Exception as e:
        st.warning(f"최신 데이터를 아직 받을 수 없습니다. 첫 자동 수집이 끝났는지 확인하세요. ({e})")
        st.stop()
    path = os.path.join(tempfile.gettempdir(), "stock_radar_public.db")
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
    config.DB_PATH = path

    st.session_state.page_loaded = time.time()

    @st.fragment(run_every=300)
    def auto_refresh():  # 5분마다 화면 전체를 다시 그려 새 데이터를 반영
        if time.time() - st.session_state.page_loaded > 290:
            st.rerun()

    auto_refresh()

db.init_db()


# ---------- 도우미 ----------
def esc(s):
    return html.escape(str(s or ""))


def safe_link(url):
    return url if str(url).startswith(("http://", "https://")) else "#"


def ago(ts, now):
    """'YYYY-MM-DD HH:MM:SS' -> '3시간 전'"""
    try:
        t = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return ts or ""
    sec = (now - t).total_seconds()
    if sec < 60:
        return "방금"
    if sec < 3600:
        return f"{int(sec // 60)}분 전"
    if sec < 86400:
        return f"{int(sec // 3600)}시간 전"
    if sec < 86400 * 7:
        return f"{int(sec // 86400)}일 전"
    return t.strftime("%Y.%m.%d")


def ymd(s):
    return f"{s[:4]}.{s[4:6]}.{s[6:8]}" if s and len(s) == 8 else (s or "")


def card(key):
    return st.container(key=f"card-{key}")


ALERT_KIND = {"trend": ("검색량 급증", "biz"), "news_spike": ("뉴스량 급증", "biz"),
              "new_biz_news": ("신사업 뉴스", "info"), "dart": ("공시", "info")}

now = datetime.now(KST).replace(tzinfo=None)
stocks = db.list_stocks()
last_run = db.get_meta("last_run")

# ---------- 사이드바 (내 PC 에서만: 종목 관리) ----------
if not PUBLIC:
    with st.sidebar:
        st.subheader("관심 종목 관리")
        with st.form("add", clear_on_submit=True):
            name = st.text_input("종목명", placeholder="예: 에코프로")
            kws = st.text_input("검색 키워드 (쉼표 구분, 비우면 종목명)", placeholder="에코프로, 에코프로 주가")
            if st.form_submit_button("종목 추가", use_container_width=True) and name.strip():
                corp = radar.add_stock(name.strip(), [k.strip() for k in kws.split(",") if k.strip()])
                st.success(f"{name} 추가됨" + ("" if corp else " (공시 추적 제외: DART 코드 없음)"))
                stocks = db.list_stocks()
        if st.button("지금 수집 실행", type="primary", use_container_width=True, disabled=not stocks):
            with st.spinner("수집 중…"):
                radar.run_once()
            st.rerun()

# ---------- 상단 ----------
status = f"<b>{esc(last_run)}</b> 업데이트" if last_run else "아직 수집 전"
refresh = " · 30분마다 자동 수집" if PUBLIC else ""
st.markdown(f"""
<div class="top">
  <div>
    <h1>📡 주식 트래픽 레이더</h1>
    <div class="desc">네이버 검색량·뉴스와 DART 공시로 관심 종목의 이상 신호를 찾아요</div>
  </div>
  <div class="live"><span class="dot"></span>{status}{refresh}</div>
</div>
""", unsafe_allow_html=True)

if db.get_meta("last_errors"):
    st.markdown('<div class="warn">마지막 수집에서 일부 데이터를 받지 못했습니다. 잠시 후 다시 시도됩니다.</div>',
                unsafe_allow_html=True)

if not stocks:
    st.info("추적할 종목이 없습니다. " + ("stocks.json 에 종목을 추가하세요." if PUBLIC
                                        else "왼쪽에서 종목을 추가한 뒤 ‘지금 수집 실행’을 누르세요."))
    st.stop()

names = [s["name"] for s in stocks]
sel = st.pills("종목", names, default=names[0], label_visibility="collapsed") or names[0]
stock = next(s for s in stocks if s["name"] == sel)
sid = stock["id"]

trend = db.get_trend(sid)
news = db.recent_news(sid, limit=1000)
disc = db.recent_disclosures(sid, limit=50)

chips = "".join(f'<span class="chip">{esc(k)}</span>' for k in stock["keywords"])
st.markdown(f"""
<div class="stock-head">
  <span class="name">{esc(stock['name'])}</span>
  <span class="code">{esc(stock['stock_code'] or '')}</span>
  <span>{chips}</span>
</div>""", unsafe_allow_html=True)

# ---------- 요약 카드 ----------
def kpi(label, value, unit="", delta=""):
    return (f'<div class="kpi"><div class="label">{label}</div>'
            f'<div class="value">{value}<small>{unit}</small></div><div class="delta">{delta}</div></div>')


if trend:
    latest = trend[-1]
    base = [p["ratio"] for p in trend[-29:-1]]
    avg = sum(base) / len(base) if base else 0
    if avg:
        pct = (latest["ratio"] - avg) / avg * 100
        cls, arrow = ("up", "▲") if pct >= 0 else ("down", "▼")
        t_delta = f'<span class="{cls}">{arrow} {abs(pct):.0f}%</span> 28일 평균 대비'
    else:
        t_delta = "비교할 기간이 부족해요"
    t_val, t_delta = f"{latest['ratio']:.0f}", f"{t_delta} · {latest['date'][5:].replace('-', '/')}"
else:
    t_val, t_delta = "-", "아직 수집 전"

day_ago, week_ago = now - timedelta(hours=24), now - timedelta(days=7)
fmt = "%Y-%m-%d %H:%M:%S"
n24 = sum(1 for n in news if n["pub_date"] >= day_ago.strftime(fmt))
spike = detector.detect_news_spike([n["pub_date"] for n in news], now=now)
n_base = [n for n in news if week_ago.strftime(fmt) <= n["pub_date"] < day_ago.strftime(fmt)]
n_avg = len(n_base) / 6 if n_base else 0
if not n_avg:
    n_delta = "평소 수치를 모으는 중"   # 기준이 쌓이기 전엔 배수를 보여주지 않음
elif spike:
    n_delta = f'<span class="up">평소의 {spike["ratio"]:g}배</span> · 하루 {n_avg:.0f}건'
else:
    n_delta = f"평소 하루 {n_avg:.0f}건"

biz7 = sum(1 for n in news if n["is_new_biz"] and n["pub_date"] >= week_ago.strftime(fmt))
d7_from = (now - timedelta(days=7)).strftime("%Y%m%d")
d7 = [d for d in disc if d["rcept_dt"] >= d7_from]
d7_biz = sum(1 for d in d7 if d["is_new_biz"])

st.markdown('<div class="kpis">'
            + kpi("검색량 지수", t_val, "", t_delta)
            + kpi("최근 24시간 뉴스", n24, "건", n_delta)
            + kpi("신사업 관련 뉴스", biz7, "건", "최근 7일 · 키워드 기준")
            + kpi("공시", len(d7), "건", f'최근 7일 · <span class="up">신사업 {d7_biz}건</span>' if d7_biz
                  else "최근 7일")
            + "</div>", unsafe_allow_html=True)

# ---------- 차트 ----------
BLUE, GRAY = "#3182f6", "#b0b8c1"
axis = dict(labelColor="#8b95a1", titleColor="#8b95a1", gridColor="#8b95a133", domainColor="#8b95a144",
            tickColor="#8b95a144", labelFontSize=11)

c1, c2 = st.columns([2, 1], gap="medium")
with c1, card("trend"):
    st.markdown('<div class="card-title">검색량 추이</div>'
                '<div class="card-sub">네이버 데이터랩 · 기간 내 최댓값 = 100 · 하루 늦게 반영</div>',
                unsafe_allow_html=True)
    if trend:
        df = pd.DataFrame(trend)
        df["date"] = pd.to_datetime(df["date"])
        df["avg"] = df["ratio"].rolling(28).mean()
        x = alt.X("date:T", title=None, axis=alt.Axis(format="%m/%d", tickCount=8, **axis))
        area = alt.Chart(df).mark_area(
            line={"color": BLUE, "strokeWidth": 2},
            color=alt.Gradient(gradient="linear", x1=1, x2=1, y1=1, y2=0,
                               stops=[alt.GradientStop(color="rgba(49,130,246,0.02)", offset=0),
                                      alt.GradientStop(color="rgba(49,130,246,0.28)", offset=1)]),
        ).encode(x=x, y=alt.Y("ratio:Q", title=None, scale=alt.Scale(domain=[0, 100]), axis=alt.Axis(**axis)),
                 tooltip=[alt.Tooltip("date:T", title="날짜", format="%Y-%m-%d"),
                          alt.Tooltip("ratio:Q", title="검색량", format=".0f")])
        avg_line = alt.Chart(df).mark_line(color=GRAY, strokeDash=[4, 4], strokeWidth=1.5).encode(
            x=x, y="avg:Q", tooltip=[alt.Tooltip("avg:Q", title="28일 평균", format=".1f")])
        st.altair_chart((area + avg_line).properties(height=260).configure_view(strokeWidth=0)
                        .configure(background="transparent"), use_container_width=True)
        st.markdown('<div class="card-sub">— 파란 영역: 검색량 &nbsp;·&nbsp; 점선: 28일 평균</div>',
                    unsafe_allow_html=True)
    else:
        st.markdown('<div class="empty">아직 수집된 검색량이 없어요.</div>', unsafe_allow_html=True)

with c2, card("newsbar"):
    st.markdown('<div class="card-title">일별 뉴스 건수</div>'
                '<div class="card-sub">최근 14일 · 수집된 기사 기준</div>', unsafe_allow_html=True)
    counts = detector.daily_counts([n["pub_date"] for n in news])
    if counts:
        days = pd.date_range(end=now.date(), periods=14)
        s = pd.Series({d: counts.get(d.strftime("%Y-%m-%d"), 0) for d in days})
        bdf = pd.DataFrame({"date": s.index, "n": s.values})
        bar = alt.Chart(bdf).mark_bar(color=BLUE, cornerRadiusTopLeft=4, cornerRadiusTopRight=4, size=12).encode(
            x=alt.X("date:T", title=None, axis=alt.Axis(format="%m/%d", tickCount=5, **axis)),
            y=alt.Y("n:Q", title=None, axis=alt.Axis(tickMinStep=1, **axis)),
            tooltip=[alt.Tooltip("date:T", title="날짜", format="%Y-%m-%d"), alt.Tooltip("n:Q", title="기사 수")])
        st.altair_chart(bar.properties(height=290).configure_view(strokeWidth=0)
                        .configure(background="transparent"), use_container_width=True)
    else:
        st.markdown('<div class="empty">아직 수집된 뉴스가 없어요.</div>', unsafe_allow_html=True)

# ---------- 목록 ----------
st.write("")
with card("lists"):
    t_news, t_disc, t_alert = st.tabs([f"뉴스 {len(news)}", f"공시 {len(disc)}", "알림 기록"])

    with t_news:
        mode = st.segmented_control("보기", ["전체", "신사업 관련"], default="전체",
                                    label_visibility="collapsed") or "전체"
        shown = [n for n in news if n["is_new_biz"]] if mode == "신사업 관련" else news
        if shown:
            rows = []
            for n in shown[:20]:
                badge = '<span class="badge biz">신사업</span>' if n["is_new_biz"] else ""
                host = urlparse(n["link"] or "").netloc.replace("www.", "")
                rows.append(f'<a class="item" href="{esc(safe_link(n["link"]))}" target="_blank">'
                            f'<div class="t">{badge}{esc(n["title"])}</div>'
                            f'<div class="m">{esc(host)} · {ago(n["pub_date"], now)}</div></a>')
            st.markdown('<div class="list">' + "".join(rows) + "</div>", unsafe_allow_html=True)
        else:
            st.markdown('<div class="empty">해당하는 뉴스가 없어요.</div>', unsafe_allow_html=True)

    with t_disc:
        if disc:
            rows = []
            for d in disc[:20]:
                badge = '<span class="badge biz">신사업</span>' if d["is_new_biz"] else ""
                url = f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={d['rcept_no']}"
                rows.append(f'<a class="item" href="{esc(url)}" target="_blank">'
                            f'<div class="t">{badge}{esc(d["report_nm"])}</div>'
                            f'<div class="m">DART · {ymd(d["rcept_dt"])}</div></a>')
            st.markdown('<div class="list">' + "".join(rows) + "</div>", unsafe_allow_html=True)
        else:
            st.markdown('<div class="empty">' + ("최근 공시가 없어요." if stock["corp_code"]
                        else "DART 기업코드가 없어 공시를 추적하지 않아요.") + "</div>", unsafe_allow_html=True)

    with t_alert:
        alerts = db.recent_alerts()
        if alerts:
            rows = []
            for a in alerts[:20]:
                label, cls = ALERT_KIND.get(a["kind"], (a["kind"], "info"))
                lines = (a["message"] or "").split("\n")
                body = lines[1] if a["kind"] in ("trend", "news_spike") and len(lines) > 1 else lines[0]
                rows.append(f'<a class="item"><div class="t"><span class="badge {cls}">{esc(label)}</span>'
                            f'{esc(a["name"] or "")} · {esc(body.replace("• ", ""))}</div>'
                            f'<div class="m">{ago(a["created_at"], now)}</div></a>')
            st.markdown('<div class="list">' + "".join(rows) + "</div>", unsafe_allow_html=True)
        else:
            st.markdown('<div class="empty">아직 알림이 없어요.</div>', unsafe_allow_html=True)

st.markdown('<div class="card-sub" style="text-align:center;margin-top:24px">'
            "데이터: 네이버 데이터랩·뉴스 검색(NAVER API HUB), DART 전자공시 · 투자 판단의 참고용입니다</div>",
            unsafe_allow_html=True)
