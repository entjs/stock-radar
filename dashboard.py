"""웹 대시보드:  streamlit run dashboard.py

- 왼쪽: 카테고리 → 종목 내비게이션
- 전체/카테고리 화면: 요약 카드 + 종목 표
- 종목 화면: 재무 요약 · 최신 뉴스 · 검색량 vs 주가 · 급증 후 주가 · 검색량 vs 매출

API 키가 없으면(= 공개 사이트) 읽기 전용으로 동작합니다.
GitHub Actions 가 30분마다 모은 데이터(DATA_URL)를 받아와 보여 주고, 5분마다 새로고침합니다.
"""
import html
import os
import tempfile
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urlparse

import altair as alt
import pandas as pd
import streamlit as st

import analysis
import config
import db
import detector
import main as radar
from collectors import dart

PUBLIC = not config.NAVER_CLIENT_ID  # 키가 없으면 수집 버튼을 숨긴 공개용 화면
KST = timezone(timedelta(hours=9))   # 클라우드 서버는 UTC 라서 한국 시간을 직접 씁니다

st.set_page_config(page_title="주식 트래픽 레이더", page_icon="📡", layout="wide",
                   initial_sidebar_state="expanded")

QP = st.query_params
DARK = QP.get("theme") == "dark"
CAT = QP.get("cat", "")
STOCK = QP.get("stock", "")


def go(cat="", stock=""):
    """버튼 클릭 시 호출: 페이지를 새로 불러오지 않고 주소와 화면만 바꿉니다."""
    params = {k: v for k, v in {"cat": cat, "stock": stock}.items() if v}
    if DARK:
        params["theme"] = "dark"
    st.query_params.from_dict(params)
    st.session_state["_scroll_top"] = True


def href(**kw):
    """현재 테마를 유지한 채 다른 화면으로 가는 링크."""
    params = {k: v for k, v in kw.items() if v}
    if DARK:
        params["theme"] = "dark"
    return "?" + urlencode(params) if params else "?"


# ---------- 스타일 ----------
st.markdown("""
<style>
@import url("https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css");
/* 부드러운 둥근 글씨: 나눔스퀘어라운드 (네이버 한글 웹폰트) */
@font-face { font-family: "NanumSquareRound"; font-weight: 300; font-display: swap; src: url("https://hangeul.pstatic.net/hangeul_static/webfont/NanumSquareRound/NanumSquareRoundL.woff2") format("woff2"); }
@font-face { font-family: "NanumSquareRound"; font-weight: 400; font-display: swap; src: url("https://hangeul.pstatic.net/hangeul_static/webfont/NanumSquareRound/NanumSquareRoundR.woff2") format("woff2"); }
@font-face { font-family: "NanumSquareRound"; font-weight: 700; font-display: swap; src: url("https://hangeul.pstatic.net/hangeul_static/webfont/NanumSquareRound/NanumSquareRoundB.woff2") format("woff2"); }
@font-face { font-family: "NanumSquareRound"; font-weight: 800; font-display: swap; src: url("https://hangeul.pstatic.net/hangeul_static/webfont/NanumSquareRound/NanumSquareRoundEB.woff2") format("woff2"); }
:root {
  --bg: #f6f7f5; --card: #ffffff; --line: #e6e8e3; --text: #18201a; --sub: #5f6b62; --muted: #8a948c;
  --brand: #1f4a2e; --brand-2: #2f6b3f; --brand-soft: #e4f0dc; --brand-ink: #2c5a1f;
  --nav: #1f4a2e; --nav-text: #d7e4d9; --nav-muted: #8fb09a; --nav-active-bg: #ffffff; --nav-active: #1f4a2e;
  --up: #d6453d; --up-soft: #fdecea; --down: #2f6fd6; --down-soft: #e8f0fd; --warn-bg: #f8e9e6; --warn: #b1452f;
}
html, body, [class*="css"], .stApp, button, input, textarea {
  font-family: "NanumSquareRound", "Pretendard Variable", Pretendard, -apple-system, sans-serif !important; }
/* 둥근 글씨는 같은 굵기에서 더 진해 보여서 한 단계씩 낮춤 */
.kpi .value, .head h1 { font-weight: 800; letter-spacing: -0.3px; }
.list .t, table.grid td, .st-key-tbl .td { font-weight: 400; }
.stApp { background: var(--bg); color: var(--text); }
.block-container { max-width: 1320px; padding-top: 1.6rem; padding-bottom: 4rem; }
[data-testid="stAppDeployButton"], footer { display: none !important; }
header[data-testid="stHeader"] { background: transparent; }
[data-testid="stExpandSidebarButton"] { background: var(--nav) !important; border-radius: 8px; }
[data-testid="stExpandSidebarButton"] svg { color: #fff !important; }

/* 사이드바 내비게이션 */
[data-testid="stSidebar"] { background: var(--nav) !important; }
[data-testid="stSidebar"] > div { background: var(--nav) !important; }
[data-testid="stSidebarHeader"] { height: 8px; padding: 0; }
[data-testid="stSidebarCollapseButton"] svg, [data-testid="stSidebarCollapsedControl"] svg { color: var(--nav-muted) !important; }
[data-testid="stSidebar"] .stMarkdown, [data-testid="stSidebar"] label, [data-testid="stSidebar"] p { color: var(--nav-text) !important; }
.nav { font-size: 14px; }
.nav .brand { color: #fff; font-weight: 800; font-size: 17px; padding: 4px 10px 14px; letter-spacing: -0.3px; }
.nav .sec { color: var(--nav-muted); font-size: 11.5px; font-weight: 600; padding: 14px 10px 6px; }
.nav a { display: flex; align-items: center; justify-content: space-between; gap: 8px; color: var(--nav-text) !important;
         text-decoration: none !important; padding: 9px 12px; border-radius: 10px; margin: 1px 0; }
.nav a:hover { background: rgba(255,255,255,0.08); }
.nav a.active { background: var(--nav-active-bg); color: var(--nav-active) !important; font-weight: 700; }
.nav a.sub { padding: 6px 12px 6px 28px; font-size: 13px; color: var(--nav-muted) !important; }
.nav a.sub.active { background: rgba(255,255,255,0.14); color: #fff !important; font-weight: 600; }
.nav .cnt { font-size: 11px; background: rgba(255,255,255,0.12); color: var(--nav-text); border-radius: 999px; padding: 1px 8px; }
.nav a.active .cnt { background: var(--brand); color: #fff; }
.nav .foot { margin-top: 18px; background: rgba(255,255,255,0.07); border-radius: 12px; padding: 12px 14px;
             color: var(--nav-muted); font-size: 12px; line-height: 1.6; }
.nav .foot b { color: #fff; font-weight: 600; }

/* 사이드바 버튼 */
[data-testid="stSidebar"] [class*="st-key-nav-"] { gap: 2px !important; }
[data-testid="stSidebar"] [class*="st-key-nav-"] button { justify-content: flex-start; border-radius: 10px;
  min-height: 0; padding: 8px 12px; border: none !important; box-shadow: none !important; }
[data-testid="stSidebar"] [class*="st-key-nav-"] button p { font-size: 14px; color: var(--nav-text); text-align: left; }
[data-testid="stSidebar"] [class*="st-key-nav-"] button:hover { background: rgba(255,255,255,0.08) !important; }
[data-testid="stSidebar"] [class*="st-key-nav-"] button[kind="primary"] { background: var(--nav-active-bg) !important; }
[data-testid="stSidebar"] [class*="st-key-nav-"] button[kind="primary"] p { color: var(--nav-active); font-weight: 700; }
[data-testid="stSidebar"] [class*="st-key-nav-sub-"] button { padding: 5px 12px 5px 28px; }
[data-testid="stSidebar"] [class*="st-key-nav-sub-"] button p { font-size: 13px; color: var(--nav-muted); }
[data-testid="stSidebar"] [class*="st-key-nav-sub-"] button[kind="primary"] { background: rgba(255,255,255,0.14) !important; }
[data-testid="stSidebar"] [class*="st-key-nav-sub-"] button[kind="primary"] p { color: #fff; font-weight: 600; }
[data-testid="stSidebar"] [class*="st-key-nav-cat-"] button p { font-weight: 600; }
[data-testid="stSidebar"] .nav .sec { padding-top: 10px; }

[data-testid="stSidebar"] [class*="st-key-nav-"] button > div,
[data-testid="stSidebar"] [class*="st-key-nav-"] button > div > span { justify-content: flex-start !important; width: 100%; }
[data-testid="stSidebar"] [class*="st-key-nav-"] button p { color: var(--nav-text) !important; }
[data-testid="stSidebar"] [class*="st-key-nav-sub-"] button p { color: var(--nav-muted) !important; }
[data-testid="stSidebar"] [class*="st-key-nav-"] button[kind="primary"] p { color: var(--nav-active) !important; }
[data-testid="stSidebar"] [class*="st-key-nav-sub-"] button[kind="primary"] p { color: #fff !important; }

/* 종목 표 (버튼 행) */
.st-key-tbl { overflow-x: auto; gap: 0 !important; }
.st-key-tbl [data-testid="stHorizontalBlock"] { flex-wrap: nowrap !important; min-width: 720px;
  border-bottom: 1px solid var(--line); padding: 3px 0; }
.st-key-tbl [data-testid="stHorizontalBlock"]:first-child { background: var(--bg); border-radius: 8px 8px 0 0; }
.st-key-tbl [data-testid="stHorizontalBlock"]:last-child { border-bottom: none; }
.st-key-tbl [data-testid="stColumn"] { min-width: 0 !important; }
.st-key-tbl .th { font-size: 12px; font-weight: 600; color: var(--muted); padding: 6px 8px; white-space: nowrap; }
.st-key-tbl .td { font-size: 13.5px; color: var(--text); padding: 0 8px; white-space: nowrap; }
.st-key-tbl .r { text-align: right; }
.st-key-tbl button { padding: 6px 8px; min-height: 0; }
.st-key-tbl button p { font-size: 14px; font-weight: 700; color: var(--text); white-space: nowrap; }
.st-key-tbl button:hover p { color: var(--brand-2); }
.st-key-tbl [data-testid="stMarkdownContainer"] p { margin: 0; }
.st-key-tbl [data-testid="stColumn"] { display: flex; align-items: center; }
.st-key-tbl [data-testid="stColumn"] > div { width: 100%; }
.st-key-tbl [data-testid="stColumn"] [data-testid="stVerticalBlock"] { gap: 0 !important; justify-content: center; min-height: 34px; }
.st-key-tbl [data-testid="stColumn"] [data-testid="stElementContainer"],
.st-key-tbl [data-testid="stColumn"] [data-testid="stMarkdown"],
.st-key-tbl [data-testid="stColumn"] [data-testid="stMarkdownContainer"] { margin: 0 !important; padding: 0 !important; }
.st-key-tbl button > div, .st-key-tbl button > div > span { justify-content: flex-start !important; }

/* 상단 */
.warnbar { background: var(--warn-bg); color: var(--warn); border-radius: 12px; padding: 10px 16px; font-size: 13.5px; margin-bottom: 16px; }
.head { display: flex; justify-content: space-between; align-items: flex-end; gap: 12px; flex-wrap: wrap; margin-bottom: 18px; }
.crumb { font-size: 12.5px; color: var(--muted); margin-bottom: 4px; }
.head h1 { font-size: 27px; font-weight: 800; color: var(--text); margin: 0; padding: 0; letter-spacing: -0.6px; }
.head .desc { margin-top: 6px; font-size: 13.5px; color: var(--sub); }
.head .desc mark, .hl { background: var(--brand-soft); color: var(--brand-ink); padding: 1px 6px; border-radius: 4px; }
.tools { display: flex; gap: 8px; align-items: center; }
.pill { display: inline-flex; align-items: center; gap: 6px; font-size: 12.5px; color: var(--brand-ink); background: var(--brand-soft);
        border-radius: 8px; padding: 5px 10px; font-weight: 600; }
.iconbtn { display: inline-flex; align-items: center; justify-content: center; width: 30px; height: 30px; border-radius: 8px;
           border: 1px solid var(--line); background: var(--card); text-decoration: none !important; font-size: 14px; }
.iconbtn:hover { border-color: var(--brand-2); }
.st-key-tools { margin-bottom: 18px; }
.st-key-tools [data-testid="stMarkdownContainer"] p { margin: 0; }
.st-key-theme_btn button { width: 32px; height: 32px; min-height: 0; padding: 0; border-radius: 8px;
  background: var(--card) !important; border: 1px solid var(--line) !important; font-size: 14px; }
.st-key-theme_btn button:hover { border-color: var(--brand-2) !important; }

/* 카드 */
.kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; margin-bottom: 16px; }
@media (max-width: 900px) { .kpis { grid-template-columns: repeat(2, 1fr); } }
.kpi { background: var(--card); border: 1px solid var(--line); border-radius: 14px; padding: 18px 20px; min-height: 118px; }
.kpi .label { font-size: 13px; color: var(--sub); }
.kpi .value { font-size: 28px; font-weight: 800; color: var(--text); margin-top: 8px; letter-spacing: -0.5px; }
.kpi .value small { font-size: 14px; font-weight: 600; color: var(--sub); margin-left: 3px; }
.kpi .note { font-size: 12.5px; margin-top: 6px; color: var(--muted); }
.kpi.main { background: var(--brand); border-color: var(--brand); }
.kpi.main .label, .kpi.main .note { color: #cfe0d3; }
.kpi.main .value, .kpi.main .value small { color: #fff; }
.up { color: var(--up) !important; font-weight: 700; }
.down { color: var(--down) !important; font-weight: 700; }
.kpi.main .up, .kpi.main .down { color: #fff !important; }

[class*="st-key-card-"] { background: var(--card); border: 1px solid var(--line); border-radius: 14px; padding: 18px 20px 14px; }
.ctitle { display: flex; align-items: center; gap: 10px; margin-bottom: 10px; }
.ctitle .ic { width: 32px; height: 32px; border-radius: 9px; border: 1px solid var(--line); display: flex; align-items: center;
              justify-content: center; font-size: 15px; }
.ctitle .t { font-size: 16px; font-weight: 700; color: var(--text); }
.ctitle .s { font-size: 12.5px; color: var(--muted); }

/* 표 */
.tw { overflow-x: auto; }
table.grid { width: 100%; border-collapse: collapse; font-size: 13.5px; }
table.grid th { text-align: left; font-weight: 600; font-size: 12px; color: var(--muted); padding: 9px 8px;
                border-bottom: 1px solid var(--line); background: var(--bg); }
table.grid td, table.grid th { white-space: nowrap; }
table.grid td { padding: 11px 8px; border-bottom: 1px solid var(--line); color: var(--text); }
table.grid tr:last-child td { border-bottom: none; }
table.grid .r { text-align: right; }
table.grid a { color: var(--text) !important; text-decoration: none !important; font-weight: 600; }
table.grid a:hover { color: var(--brand-2) !important; }
.badge { display: inline-block; font-size: 11.5px; font-weight: 600; border-radius: 6px; padding: 2px 8px;
         background: var(--brand-soft); color: var(--brand-ink); border: 1px solid rgba(47,107,63,0.18); }
.badge.red { background: var(--up-soft); color: var(--up); border-color: transparent; }
.dim { color: var(--muted); }

/* 목록 */
.list a.item { display: block; text-decoration: none !important; padding: 11px 2px; border-bottom: 1px solid var(--line); }
.list a.item:last-child { border-bottom: none; }
.list a.item:hover .t { color: var(--brand-2); }
.list .t { font-size: 14.5px; font-weight: 500; color: var(--text); line-height: 1.45; }
.list .m { font-size: 12px; color: var(--muted); margin-top: 3px; }
.empty { color: var(--muted); font-size: 14px; padding: 16px 2px; }
.mini { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; }
.mini > div { background: var(--bg); border-radius: 10px; padding: 10px 12px; }
.mini .l { font-size: 12px; color: var(--muted); }
.mini .v { font-size: 17px; font-weight: 700; color: var(--text); margin-top: 2px; }
.mini .n { font-size: 12px; margin-top: 2px; }
.caption { font-size: 12px; color: var(--muted); margin-top: 6px; line-height: 1.5; }
.why-h { font-weight: 700; font-size: 15px; color: var(--text); margin-top: 6px; padding-top: 12px; border-top: 1px solid var(--line); }
.caption a { color: var(--brand-2); }
[role="tab"] { font-size: 14.5px; font-weight: 600; }
.stButton button { border-radius: 9px; }
</style>
""", unsafe_allow_html=True)

if DARK:
    st.markdown("""
<style>
:root {
  --bg: #0f1411; --card: #171e19; --line: #26302a; --text: #e8ede9; --sub: #a7b3aa; --muted: #7f8b83;
  --brand: #2f6b3f; --brand-2: #6fb37f; --brand-soft: #1f3324; --brand-ink: #a9d8b3;
  --nav: #0b120d; --nav-active-bg: #2f6b3f; --nav-active: #ffffff;
  --up: #ff6b62; --up-soft: #3a1f1d; --down: #6aa2ff; --down-soft: #1b2740; --warn-bg: #3a221d; --warn: #ff9a85;
}
.stApp p, .stApp label, .stApp span { color: inherit; }
.stMarkdown, [data-testid="stWidgetLabel"] { color: var(--text) !important; }
[role="tab"] { color: var(--sub) !important; }
[role="tab"][aria-selected="true"] { color: var(--brand-2) !important; }
[data-testid="stMain"] .stButton button:not([kind="tertiary"]), [data-testid="stButtonGroup"] button {
  background: var(--card) !important; color: var(--sub) !important; border-color: var(--line) !important; }
[data-testid="stButtonGroup"] button[aria-checked="true"] { background: var(--brand-soft) !important;
  color: var(--brand-ink) !important; border-color: var(--brand-2) !important; }
.st-key-tbl button { background: transparent !important; }
input, textarea { background: var(--card) !important; color: var(--text) !important; }
</style>
""", unsafe_allow_html=True)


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
    return html.escape(str(s if s is not None else ""))


def safe_link(url):
    return url if str(url).startswith(("http://", "https://")) else "#"


def ago(ts, now):
    try:
        t = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return ts or ""
    sec = (now - t).total_seconds()
    if sec < 3600:
        return f"{max(int(sec // 60), 0)}분 전"
    if sec < 86400:
        return f"{int(sec // 3600)}시간 전"
    if sec < 86400 * 7:
        return f"{int(sec // 86400)}일 전"
    return t.strftime("%Y.%m.%d")


def ymd(s):
    return f"{s[:4]}.{s[4:6]}.{s[6:8]}" if s and len(s) == 8 else (s or "")


def won(v):
    """원 → '2.35조' / '5,290억'"""
    if v is None:
        return "—"
    eok = v / 1e8
    if abs(eok) >= 10000:
        return f"{eok / 10000:,.2f}조"
    return f"{eok:,.0f}억"


def pct(v, digits=1, plus=True):
    if v is None:
        return '<span class="dim">—</span>'
    cls, arrow = ("up", "▲") if v > 0 else (("down", "▼") if v < 0 else ("dim", ""))
    return f'<span class="{cls}">{arrow}{abs(v):.{digits}f}%</span>'


def short_q(period):
    """'2026 Q3' -> '26.3Q'"""
    try:
        y, q = period.split(" Q")
        return f"{y[2:]}.{q}Q"
    except (AttributeError, ValueError):
        return period or ""


def card(key):
    return st.container(key=f"card-{key}")


def ctitle(icon, title, sub=""):
    st.markdown(f'<div class="ctitle"><div class="ic">{icon}</div><div><div class="t">{title}</div>'
                f'<div class="s">{sub}</div></div></div>', unsafe_allow_html=True)


def kpi(label, value, unit="", note="", main=False):
    return (f'<div class="kpi{" main" if main else ""}"><div class="label">{label}</div>'
            f'<div class="value">{value}<small>{unit}</small></div><div class="note">{note}</div></div>')


AX = dict(labelColor="#8a948c", titleColor="#8a948c", gridColor="#8a948c26", domainColor="#8a948c44",
          tickColor="#8a948c44", labelFontSize=11, titleFontSize=11, titleFontWeight=500)
GREEN, GREEN2, RED, BLUE = "#2f6b3f", "#7fb069", "#d6453d", "#2f6fd6"


def chart(c, height):
    return (c.properties(height=height).configure_view(strokeWidth=0)
            .configure(background="transparent", font="NanumSquareRound, Pretendard, sans-serif"))


@st.cache_data(ttl=300, show_spinner=False)
def stock_stats(stock_id, db_path, stamp):
    """종목 표·요약 카드용 지표 (검색량 변화, 주가 등락, 매출 증가율)."""
    trend, prices = db.get_trend(stock_id), db.get_prices(stock_id)
    out = {"trend_chg": None, "trend_latest": None, "ret1": None, "ret20": None, "close": None,
           "rev_yoy": None, "rev_period": None, "spike": False, "exp_yoy": None, "exp_ym": None}
    if len(trend) >= 35:
        recent = [p["ratio"] for p in trend[-7:]]
        base = [p["ratio"] for p in trend[-35:-7]]
        avg, r7 = sum(base) / len(base), sum(recent) / len(recent)
        out["trend_latest"] = r7
        out["trend_chg"] = (r7 / avg - 1) * 100 if avg else None
        out["spike"] = bool(detector.detect_trend_spike([{"date": p["date"], "ratio": p["ratio"]} for p in trend]))
    if len(prices) >= 2:
        c = [p["close"] for p in prices]
        out["close"] = c[-1]
        out["ret1"] = (c[-1] / c[-2] - 1) * 100
        if len(c) >= 21:
            out["ret20"] = (c[-1] / c[-21] - 1) * 100
    q = analysis.yoy(dart.to_quarters(db.get_financials(stock_id)))
    q = [x for x in q if x.get("revenue_yoy") is not None]
    if q:
        out["rev_yoy"], out["rev_period"] = q[-1]["revenue_yoy"], q[-1]["period"]
    st_ = next((x for x in stocks if x["id"] == stock_id), None)
    if st_ and st_.get("exports"):
        ex = analysis.export_yoy(db.get_exports(st_["exports"][0]["hs"]))
        if ex and ex[-1]["yoy"] is not None:
            out["exp_yoy"], out["exp_ym"] = ex[-1]["yoy"], ex[-1]["ym"]
    return out


now = datetime.now(KST).replace(tzinfo=None)
stocks = db.list_stocks()
last_run = db.get_meta("last_run")
cats = []
for s in stocks:
    c = s.get("category") or "기타"
    if c not in cats:
        cats.append(c)
by_cat = {c: [s for s in stocks if (s.get("category") or "기타") == c] for c in cats}
stamp = last_run or ""

# ---------- 사이드바: 카테고리 → 종목 (버튼이라 페이지 새로고침 없이 이동) ----------
with st.sidebar:
    st.markdown('<div class="nav"><div class="brand">📡 트래픽 레이더</div><div class="sec">개요</div></div>',
                unsafe_allow_html=True)
    with st.container(key="nav-top"):
        st.button(f"전체 현황 · {len(stocks)}", key="nav_all", on_click=go, use_container_width=True,
                  type="primary" if not CAT and not STOCK else "tertiary")
    st.markdown('<div class="nav"><div class="sec">소비재 카테고리</div></div>', unsafe_allow_html=True)
    for i, c in enumerate(cats):
        is_open = CAT == c  # 고른 카테고리만 펼쳐서 하위 종목을 보여 줌 (종목 화면에서도 cat 이 함께 넘어옴)
        with st.container(key=f"nav-cat-{i}"):
            st.button(f"{'▾' if is_open else '▸'} {c} · {len(by_cat[c])}", key=f"nav_c_{i}", on_click=go, args=(c,),
                      use_container_width=True, type="primary" if is_open and not STOCK else "tertiary")
        if not is_open:
            continue
        with st.container(key=f"nav-sub-{i}"):
            for s_ in by_cat[c]:
                st.button(s_["name"], key=f"nav_s_{s_['id']}", on_click=go, args=(c, s_["name"]),
                          use_container_width=True, type="primary" if STOCK == s_["name"] else "tertiary")
    st.markdown(f'<div class="nav"><div class="foot">마지막 수집<br><b>{esc(last_run or "-")}</b><br>'
                f'{"30분마다 자동 수집" if PUBLIC else "내 PC 모드"}</div></div>', unsafe_allow_html=True)

    if not PUBLIC:
        with st.expander("종목 관리 (내 PC)"):
            st.caption("공개 사이트 종목은 stocks.json 으로 관리합니다.")
            if st.button("지금 수집 실행", type="primary", use_container_width=True, disabled=not stocks):
                with st.spinner("수집 중…"):
                    radar.run_once()
                st.rerun()


# ---------- 상단 ----------
def toggle_theme():
    """다크/라이트 전환: 주소의 theme 값만 바꾸고 새로고침 없이 다시 그림."""
    params = {k: v for k, v in {"cat": CAT, "stock": STOCK}.items() if v}
    if not DARK:
        params["theme"] = "dark"
    st.query_params.from_dict(params)


def header(crumb, title, desc):
    icon, tip = ("☀️", "라이트 모드") if DARK else ("🌙", "다크 모드")
    if db.get_meta("last_errors"):
        st.markdown('<div class="warnbar">⚠ 마지막 수집에서 일부 데이터를 받지 못했습니다. 다음 수집 때 다시 시도합니다.</div>',
                    unsafe_allow_html=True)
    left, right = st.columns([7, 3], vertical_alignment="bottom")
    left.markdown(f'<div class="head"><div><div class="crumb">{crumb}</div><h1>{title}</h1>'
                  f'<div class="desc">{desc}</div></div></div>', unsafe_allow_html=True)
    with right, st.container(horizontal=True, horizontal_alignment="right", vertical_alignment="center",
                             key="tools", gap="small"):
        st.markdown(f'<span class="pill">🗓 기준 {esc(last_run or "-")}</span>', unsafe_allow_html=True)
        st.button(icon, key="theme_btn", help=tip, on_click=toggle_theme)


if not stocks:
    header("개요", "주식 트래픽 레이더", "추적할 종목이 없습니다. stocks.json 에 종목을 추가하세요.")
    st.stop()

stock = next((s for s in stocks if s["name"] == STOCK), None)


# =====================================================================
# 전체 / 카테고리 화면
# =====================================================================
def overview():
    scope = by_cat.get(CAT, stocks) if CAT else stocks
    title = CAT if CAT else "전체 현황"
    header(f"개요 · {esc(CAT or '전체')}", esc(title),
           f'<mark>소비재 {len(scope)}개 종목</mark> — 검색 트래픽이 주가·매출로 이어지는지 추적합니다')
    stats = {s["id"]: stock_stats(s["id"], config.DB_PATH, stamp) for s in scope}

    spikes = [s for s in scope if stats[s["id"]]["spike"]]
    r20 = [stats[s["id"]]["ret20"] for s in scope if stats[s["id"]]["ret20"] is not None]
    tchg = [stats[s["id"]]["trend_chg"] for s in scope if stats[s["id"]]["trend_chg"] is not None]
    week = (now - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
    biz = sum(1 for s in scope for n in db.recent_news(s["id"], limit=300) if n["is_new_biz"] and n["pub_date"] >= week)
    avg = (lambda xs: sum(xs) / len(xs) if xs else None)
    st.markdown('<div class="kpis">'
                + kpi("추적 종목", len(scope), "개", f"카테고리 {len({s.get('category') for s in scope})}개", main=True)
                + kpi("검색량 급증 종목", len(spikes), "개",
                      ", ".join(esc(s["name"]) for s in spikes[:3]) or "최근 급증 없음")
                + kpi("평균 검색량 변화", f"{avg(tchg):+.0f}" if tchg else "—", "%", "최근 7일 vs 이전 28일 평균")
                + kpi("평균 주가 등락", f"{avg(r20):+.1f}" if r20 else "—", "%",
                      f"20거래일 · 신사업 뉴스 {biz}건(7일)")
                + "</div>", unsafe_allow_html=True)

    left, right = st.columns([4, 8], gap="medium")
    with left, card("cat-traffic"):
        ctitle("📈", "카테고리별 검색량·주가 변화", "검색량: 최근 7일 vs 이전 28일 · 주가: 20거래일")
        rows = []
        for c in ([CAT] if CAT else cats):
            vals = [stats_all(s)["trend_chg"] for s in by_cat[c]]
            vals = [v for v in vals if v is not None]
            r = [stats_all(s)["ret20"] for s in by_cat[c]]
            r = [v for v in r if v is not None]
            rows.append({"카테고리": c, "검색량": round(avg(vals), 1) if vals else 0,
                         "주가20일": round(avg(r), 1) if r else 0})
        df = pd.DataFrame(rows)
        if CAT:
            df = pd.DataFrame([{"카테고리": s["name"], "검색량": round(stats[s["id"]]["trend_chg"] or 0, 1),
                                "주가20일": round(stats[s["id"]]["ret20"] or 0, 1)} for s in scope])
        long = df.melt("카테고리", var_name="지표", value_name="값")
        bars = alt.Chart(long).mark_bar(cornerRadius=3, size=12).encode(
            y=alt.Y("카테고리:N", title=None, sort=None, axis=alt.Axis(**AX)),
            x=alt.X("값:Q", title="%", axis=alt.Axis(**AX)),
            yOffset="지표:N",
            color=alt.Color("지표:N", scale=alt.Scale(domain=["검색량", "주가20일"], range=[GREEN, GREEN2]),
                            legend=alt.Legend(orient="bottom", title=None, labelColor="#8a948c")),
            tooltip=["카테고리", "지표", alt.Tooltip("값:Q", format="+.1f")])
        st.altair_chart(chart(bars, 60 + 48 * len(df)), use_container_width=True)
        st.markdown('<div class="caption">검색량은 대표 브랜드 키워드 기준(네이버 데이터랩), 주가는 최근 20거래일 등락률입니다.</div>',
                    unsafe_allow_html=True)

    with right, card("stock-table"):
        ctitle("🗂", "종목별 현황", "종목명을 누르면 상세 화면으로 이동")
        widths = [2.3, 1.5, 1.0, 1.1, 0.8, 0.9, 1.4, 1.4]
        heads = ["종목", "카테고리", "검색량 7일", "현재가", "1일", "20일", "매출 YoY", "수출 YoY"]
        with st.container(key="tbl"):
            for col, h, w in zip(st.columns(widths, gap=None), heads, range(8)):
                col.markdown(f'<div class="th{" r" if w >= 2 else ""}">{h}</div>', unsafe_allow_html=True)
            for s_ in scope:
                x = stats[s_["id"]]
                cols = st.columns(widths, gap=None, vertical_alignment="center")
                label = s_["name"] + ("  :red-badge[급증]" if x["spike"] else "")
                cols[0].button(label, key=f"row_{s_['id']}", on_click=go, args=(s_.get("category"), s_["name"]),
                               type="tertiary")
                close = f'{x["close"]:,.0f}' if x["close"] else "—"
                rev = pct(x["rev_yoy"]) + (f' <span class="dim">{short_q(x["rev_period"])}</span>' if x["rev_period"] else "")
                exp = pct(x["exp_yoy"]) + (f' <span class="dim">{x["exp_ym"][2:4]}.{x["exp_ym"][4:]}</span>'
                                           if x["exp_ym"] else "")
                cells = [f'<span class="badge">{esc(s_.get("category") or "기타")}</span>', pct(x["trend_chg"], 0),
                         close, pct(x["ret1"]), pct(x["ret20"]), rev, exp]
                for i, (col, v) in enumerate(zip(cols[1:], cells)):
                    col.markdown(f'<div class="td{" r" if i >= 1 else ""}">{v}</div>', unsafe_allow_html=True)


def stats_all(s):
    return stock_stats(s["id"], config.DB_PATH, stamp)


# =====================================================================
# 종목 화면
# =====================================================================
def num(n):
    """12,345 → 1.2만, 123,456,789 → 1.2억."""
    if n is None:
        return "—"
    if n >= 1e8:
        return f"{n / 1e8:.1f}억"
    if n >= 1e4:
        return f"{n / 1e4:.1f}만"
    return f"{n:,.0f}"


def yt_link(vid):
    return f"https://www.youtube.com/watch?v={vid}" if vid and vid.replace("-", "").replace("_", "").isalnum() else ""


def video_items(videos):
    return "".join(f'<a class="item" href="{esc(yt_link(v["id"]))}" target="_blank"><div class="t">▶ {esc(v["title"])}</div>'
                   f'<div class="m">{esc(v["channel"])} · 조회 {num(v["views"])}</div></a>' for v in videos)


def spike_reason(s, day, ev):
    """검색량 급증일을 눌렀을 때: 그 전날~다음날 뉴스와 유튜브 인기 영상을 원인 후보로 보여 줍니다."""
    d = datetime.strptime(day, "%Y-%m-%d")
    start, end = d - timedelta(days=1), d + timedelta(days=2)
    hit = ev[ev["day"] == day]
    chg = f' · 평소보다 <b>+{hit.iloc[0]["change_pct"]}%</b>' if not hit.empty and pd.notna(hit.iloc[0]["change_pct"]) else ""
    news = db.news_between(s["id"], start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d"), limit=8)
    yt = [r for r in db.get_youtube(s["id"]) if start.strftime("%Y-%m-%d") <= r["date"] < end.strftime("%Y-%m-%d")]
    videos = sorted((v for r in yt for v in r["top"]), key=lambda v: v["views"], reverse=True)[:3]
    naver = "https://search.naver.com/search.naver?" + urlencode(
        {"where": "news", "query": s["keywords"][0], "sort": 0, "pd": 3,
         "ds": start.strftime("%Y.%m.%d"), "de": (end - timedelta(days=1)).strftime("%Y.%m.%d")})

    st.markdown(f'<div class="why-h">🔎 {d:%Y.%m.%d} 검색량 급증 — 원인 후보{chg}</div>'
                f'<div class="caption" style="margin:2px 0 8px">전날부터 다음 날까지 나온 뉴스와 유튜브 영상입니다. '
                "신사업 키워드가 들어간 기사를 먼저 보여 줘요.</div>", unsafe_allow_html=True)
    if news:
        rows = []
        for n in news:
            badge = '<span class="badge red">신사업</span> ' if n["is_new_biz"] else ""
            host = urlparse(n["link"] or "").netloc.replace("www.", "")
            rows.append(f'<a class="item" href="{esc(safe_link(n["link"]))}" target="_blank">'
                        f'<div class="t">{badge}{esc(n["title"])}</div>'
                        f'<div class="m">{esc(host)} · {esc(n["pub_date"][:16])}</div></a>')
        st.markdown('<div class="list">' + "".join(rows) + "</div>", unsafe_allow_html=True)
    else:
        st.markdown('<div class="empty" style="padding:14px">이 기간에 모아 둔 기사가 없어요. '
                    "뉴스는 수집을 시작한 뒤부터 쌓이고 네이버 API 로는 지난 날짜를 골라 받을 수 없어서, "
                    "오래된 급증일은 아래 링크로 그날 기사를 확인해 주세요.</div>", unsafe_allow_html=True)
    if videos:
        st.markdown('<div class="caption" style="margin:10px 0 4px"><b>유튜브 인기 영상</b></div>'
                    f'<div class="list">{video_items(videos)}</div>', unsafe_allow_html=True)
    st.markdown(f'<div class="caption" style="margin-top:8px"><a href="{esc(naver)}" target="_blank">'
                f'네이버 뉴스에서 이 날짜 기사 전체 보기 ↗</a></div>', unsafe_allow_html=True)


def youtube_card(s):
    rows = db.get_youtube(s["id"])
    kws = s.get("yt_keywords") or s["keywords"]
    chips = " ".join(f'<span class="badge">{esc(k)}</span>' for k in kws)
    ctitle("▶️", "유튜브 반응", f"하루에 올라온 영상 수(쇼츠 포함)와 조회수 · 검색어 {chips}")
    if not rows:
        msg = ("아직 수집된 유튜브 데이터가 없어요." if PUBLIC
               else "아직 데이터가 없어요. .env 에 YOUTUBE_API_KEY 를 넣으면 다음 수집부터 하루 단위로 쌓여요.")
        st.markdown(f'<div class="empty">{msg}</div>', unsafe_allow_html=True)
        return
    last = rows[-1]
    recent = rows[-7:]
    prev = rows[-35:-7]
    avg7 = sum(r["videos"] for r in recent) / len(recent)
    avg_prev = sum(r["videos"] for r in prev) / len(prev) if prev else None
    chg = (avg7 / avg_prev - 1) * 100 if avg_prev else None
    cnt = f'{last["videos"]}{"+" if last["capped"] else ""}'
    ymd = lambda s_: s_.replace("-", ".")  # noqa: E731  'YYYY-MM-DD' → 'YYYY.MM.DD'
    st.markdown(
        '<div class="mini">'
        f'<div><div class="l">{ymd(last["date"])} 새 영상</div><div class="v">{cnt}개</div>'
        f'<div class="n dim">하루 최대 100개까지 셉니다</div></div>'
        f'<div><div class="l">최근 7일 하루 평균</div><div class="v">{avg7:.1f}개</div>'
        f'<div class="n">{"이전 4주 대비 " + pct(chg, 0) if chg is not None else "비교할 이전 기간이 아직 없어요"}</div></div>'
        f'<div><div class="l">{ymd(last["date"])} 영상 조회수 합</div><div class="v">{num(last["views"])}</div>'
        f'<div class="n dim">수집 시점 기준</div></div>'
        '</div>', unsafe_allow_html=True)

    left_, right_ = st.columns([7, 5], gap="medium")
    with left_:
        df = pd.DataFrame([{"date": pd.Timestamp(r["date"]), "영상": r["videos"], "조회수": r["views"]} for r in rows[-90:]])
        xd = alt.X("date:T", title=None, axis=alt.Axis(format="%m.%d", tickCount=8, **AX))
        bars = alt.Chart(df).mark_bar(color=GREEN2, cornerRadiusTopLeft=2, cornerRadiusTopRight=2).encode(
            x=xd, y=alt.Y("영상:Q", title="새 영상 수", axis=alt.Axis(**AX)),
            tooltip=[alt.Tooltip("date:T", title="날짜", format="%Y-%m-%d"), alt.Tooltip("영상:Q", title="새 영상"),
                     alt.Tooltip("조회수:Q", title="조회수 합", format=",.0f")])
        ln = alt.Chart(df).mark_line(color=GREEN, strokeWidth=2, point=alt.OverlayMarkDef(color=GREEN, size=20)).encode(
            x=xd, y=alt.Y("조회수:Q", title="조회수 합", axis=alt.Axis(orient="right", format="~s", **AX)))
        st.altair_chart(chart(alt.layer(bars, ln).resolve_scale(y="independent"), 240), use_container_width=True)
    with right_:
        if last["top"]:
            st.markdown(f'<div class="caption" style="margin-bottom:4px"><b>{ymd(last["date"])} 조회수 상위</b></div>'
                        f'<div class="list">{video_items(last["top"][:4])}</div>', unsafe_allow_html=True)
    st.markdown('<div class="caption">조회수는 수집한 시점 값이라 시간이 지나면 더 늘어요. 날짜끼리 비교할 땐 영상 수가 더 공정합니다. '
                '검색어는 stocks.json 의 yt_keywords 로 따로 정할 수 있어요(예: 해외 반응을 보려면 "buldak").</div>',
                unsafe_allow_html=True)


def stock_page(s):
    sid = s["id"]
    chips = " ".join(f'<span class="badge">{esc(k)}</span>' for k in s["keywords"])
    header(f'{esc(s.get("category") or "기타")} · {esc(s["name"])}',
           f'{esc(s["name"])} <span style="font-size:15px;color:var(--muted);font-weight:500">{esc(s["stock_code"] or "")}</span>',
           f"검색 키워드 {chips}")
    x = stats_all(s)
    trend, prices = db.get_trend(sid), db.get_prices(sid)
    quarters = analysis.yoy(dart.to_quarters(db.get_financials(sid)))
    last_q = quarters[-1] if quarters else None

    close = f'{x["close"]:,.0f}' if x["close"] else "—"
    st.markdown('<div class="kpis">'
                + kpi("현재가", close, "원", f'전일 대비 {pct(x["ret1"])}' if x["ret1"] is not None else "주가 수집 전", main=True)
                + kpi("검색량 (7일 평균)", f'{x["trend_latest"]:.0f}' if x["trend_latest"] is not None else "—", "",
                      f'이전 28일 대비 {pct(x["trend_chg"], 0)}' + (' <span class="badge red">급증</span>' if x["spike"] else ""))
                + kpi("주가 20일 등락", f'{x["ret20"]:+.1f}' if x["ret20"] is not None else "—", "%", "최근 20거래일")
                + kpi("최근 분기 매출", won(last_q["revenue"]) if last_q else "—", "",
                      (f'{last_q["period"]} · YoY {pct(last_q.get("revenue_yoy"))}' if last_q else "DART 실적 수집 전"))
                + "</div>", unsafe_allow_html=True)

    # --- 재무 요약 | 최신 뉴스 ---
    left, right = st.columns([5, 7], gap="medium")
    with left, card("fin"):
        ctitle("📊", "재무 요약", "DART 분기 실적 · 연결 기준(없으면 별도)")
        if quarters:
            trs = []
            for q in reversed(quarters[-6:]):
                opm = (q["op_income"] / q["revenue"] * 100) if q.get("revenue") and q.get("op_income") is not None else None
                trs.append(f'<tr><td>{esc(q["period"])}</td><td class="r">{won(q["revenue"])}</td>'
                           f'<td class="r">{won(q["op_income"])}</td>'
                           f'<td class="r">{"—" if opm is None else f"{opm:.1f}%"}</td>'
                           f'<td class="r">{pct(q.get("revenue_yoy"))}</td></tr>')
            st.markdown('<div class="tw"><table class="grid"><tr><th>분기</th><th class="r">매출액</th><th class="r">영업이익</th>'
                        '<th class="r">이익률</th><th class="r">매출 YoY</th></tr>' + "".join(trs) + "</table></div>",
                        unsafe_allow_html=True)
        else:
            st.markdown('<div class="empty">아직 수집된 실적이 없어요.</div>', unsafe_allow_html=True)

    with right, card("news"):
        news = db.recent_news(sid, limit=300)
        ctitle("📰", "최신 뉴스", f"네이버 뉴스 · 수집 {len(news)}건")
        key = f"more_news_{sid}"
        expanded = st.session_state.get(key, False)
        shown = news[:30] if expanded else news[:5]
        if shown:
            rows = []
            for n in shown:
                badge = '<span class="badge red">신사업</span> ' if n["is_new_biz"] else ""
                host = urlparse(n["link"] or "").netloc.replace("www.", "")
                rows.append(f'<a class="item" href="{esc(safe_link(n["link"]))}" target="_blank">'
                            f'<div class="t">{badge}{esc(n["title"])}</div>'
                            f'<div class="m">{esc(host)} · {ago(n["pub_date"], now)}</div></a>')
            st.markdown('<div class="list">' + "".join(rows) + "</div>", unsafe_allow_html=True)
            if len(news) > 5:
                if st.button("접기 ▲" if expanded else f"뉴스 더 보기 ▼ ({min(len(news), 30) - 5}건)",
                             key=f"btn_{key}", use_container_width=True):
                    st.session_state[key] = not expanded
                    st.rerun()
        else:
            st.markdown('<div class="empty">아직 수집된 뉴스가 없어요.</div>', unsafe_allow_html=True)

    # --- 검색량 vs 주가 ---
    st.write("")
    with card("tp"):
        ctitle("🔀", "검색량 vs 주가", "초록 영역: 검색량(왼쪽 축) · 선: 종가(오른쪽 축) · 빨간 점: 검색량 급증일")
        periods = {"1주일": 7, "1달": 31, "6개월": 183, "1년": 365, "3년": 1100}
        period = st.segmented_control("기간", list(periods), default="1년",
                                      label_visibility="collapsed", key=f"period_{sid}") or "1년"
        days = periods[period]
        since = (now - timedelta(days=days)).strftime("%Y-%m-%d")
        if trend and prices:
            t = pd.DataFrame([p for p in trend if p["date"] >= since])
            p_ = pd.DataFrame([p for p in prices if p["date"] >= since])
            t["date"], p_["date"] = pd.to_datetime(t["date"]), pd.to_datetime(p_["date"])
            ev = pd.DataFrame([e for e in analysis.spike_events(trend) if e["date"] >= since])
            short = days <= 31
            # 짧은 기간은 0~100 고정 축이면 변화가 바닥에 깔려 안 보이므로 축을 데이터에 맞춥니다.
            y_scale = alt.Scale(zero=False, nice=True) if short else alt.Scale(domain=[0, 100])
            x_ = alt.X("date:T", title=None, axis=alt.Axis(
                format="%m.%d" if short else "%y.%m", tickCount={"interval": "day", "step": 1} if days <= 7 else 8, **AX))
            area = alt.Chart(t).mark_area(color=GREEN, opacity=0.18, line={"color": GREEN, "strokeWidth": 1.2},
                                          point={"color": GREEN, "size": 30} if short else False).encode(
                x=x_, y=alt.Y("ratio:Q", title="검색량", scale=y_scale, axis=alt.Axis(**AX)),
                tooltip=[alt.Tooltip("date:T", title="날짜", format="%Y-%m-%d"), alt.Tooltip("ratio:Q", title="검색량", format=".0f")])
            ink = "#18201a" if not DARK else "#e8ede9"
            line = alt.Chart(p_).mark_line(color=ink, strokeWidth=1.6, point={"color": ink, "size": 30} if short else False).encode(
                x=x_, y=alt.Y("close:Q", title="종가", scale=alt.Scale(zero=False), axis=alt.Axis(orient="right", format=",.0f", **AX)),
                tooltip=[alt.Tooltip("date:T", title="날짜", format="%Y-%m-%d"), alt.Tooltip("close:Q", title="종가", format=",.0f")])
            layers = [area]
            pick = alt.selection_point(name="spike", fields=["day"], on="click", empty=False)
            if not ev.empty:
                ev["day"] = ev["date"]  # 클릭하면 이 글자 그대로 돌려받음
                ev["date"] = pd.to_datetime(ev["date"])
                layers.append(alt.Chart(ev).mark_point(filled=True, cursor="pointer").encode(
                    x=x_, y=alt.Y("ratio:Q", scale=y_scale, axis=None),
                    color=alt.value(RED),
                    size=alt.condition(pick, alt.value(160), alt.value(70)),
                    stroke=alt.condition(pick, alt.value(ink), alt.value(RED)),
                    tooltip=[alt.Tooltip("date:T", title="급증일", format="%Y-%m-%d"),
                             alt.Tooltip("change_pct:Q", title="평균 대비 %")]).add_params(pick))
            c = alt.layer(alt.layer(*layers), line).resolve_scale(y="independent")
            if ev.empty:
                # 급증 점이 없으면 'spike' 선택이 차트에 없으므로 클릭을 켜면 오류가 납니다.
                st.altair_chart(chart(c, 300), use_container_width=True, key=f"tp_chart_{sid}_{period}")
                event = None
            else:
                event = st.altair_chart(chart(c, 300), use_container_width=True, on_select="rerun",
                                        selection_mode="spike", key=f"tp_chart_{sid}_{period}")
            picked = (event.selection.get("spike") or [{}])[0].get("day") if event else None
            if picked:
                spike_reason(s, picked, ev)
            elif not ev.empty:
                st.markdown('<div class="caption">빨간 점(검색량 급증일)을 누르면 그날 무슨 일이 있었는지 '
                            '뉴스·유튜브에서 원인 후보를 찾아 보여 줍니다.</div>', unsafe_allow_html=True)
        else:
            st.markdown('<div class="empty">검색량 또는 주가 데이터가 아직 없어요.</div>', unsafe_allow_html=True)

    # --- 유튜브 반응 ---
    st.write("")
    with card("yt"):
        youtube_card(s)

    # --- 급증 후 주가 | 시차 상관 ---
    st.write("")
    left, right = st.columns([7, 5], gap="medium")
    with left, card("event"):
        ctitle("⚡", "검색량 급증 뒤 주가는?", "급증일 전날 종가 기준 수익률 · 최근 3년")
        events = analysis.event_returns(prices, analysis.spike_events(trend))
        base = analysis.normal_returns(prices)
        if events:
            sm = analysis.summarize(events)
            cells = []
            for h, lab in ((1, "당일"), (5, "5거래일"), (20, "20거래일")):
                diff = None if sm[f"r{h}"] is None or base[f"r{h}"] is None else sm[f"r{h}"] - base[f"r{h}"]
                cells.append(f'<div><div class="l">{lab} 평균</div><div class="v">{pct(sm[f"r{h}"])}</div>'
                             f'<div class="n dim">평소 {base[f"r{h}"] if base[f"r{h}"] is not None else "—"}% · '
                             f'상승확률 {sm[f"win{h}"] if sm[f"win{h}"] is not None else "—"}%</div></div>')
            st.markdown(f'<div class="mini">{"".join(cells)}</div>', unsafe_allow_html=True)
            trs = []
            for e in reversed(events[-8:]):
                trs.append(f'<tr><td>{esc(e["date"])}</td><td class="r">+{e["change_pct"]}%</td>'
                           f'<td class="r">{pct(e.get("r1"))}</td><td class="r">{pct(e.get("r5"))}</td>'
                           f'<td class="r">{pct(e.get("r20"))}</td></tr>')
            st.markdown('<div style="height:10px"></div><table class="grid"><tr><th>급증일</th><th class="r">검색량</th>'
                        '<th class="r">당일</th><th class="r">5일</th><th class="r">20일</th></tr>'
                        + "".join(trs) + "</table></div>", unsafe_allow_html=True)
            st.markdown(f'<div class="caption">급증 {sm["n"]}회 기준. "평소"는 아무 날이나 샀을 때의 평균입니다. '
                        "표본이 적으면 우연일 수 있어요.</div>", unsafe_allow_html=True)
        else:
            st.markdown('<div class="empty">아직 뚜렷한 검색량 급증이 없거나 주가 데이터가 부족해요.</div>',
                        unsafe_allow_html=True)

    with right, card("lag"):
        ctitle("⏱", "검색량이 주가를 앞서나?", "주간 검색량 변화율과 N주 뒤 주가 수익률의 상관계수")
        ll = [r for r in analysis.lead_lag(trend, prices) if r["corr"] is not None]
        if ll:
            df = pd.DataFrame(ll)
            df["시차"] = df["lag"].map(lambda v: "같은 주" if v == 0 else f"{v}주 뒤")
            bars = alt.Chart(df).mark_bar(cornerRadius=3, size=26).encode(
                x=alt.X("시차:N", sort=None, title=None, axis=alt.Axis(labelAngle=0, **AX)),
                y=alt.Y("corr:Q", title="상관계수", scale=alt.Scale(domain=[-0.5, 0.5]), axis=alt.Axis(**AX)),
                color=alt.condition("datum.corr >= 0", alt.value(GREEN), alt.value("#b9c4bb")),
                tooltip=["시차", alt.Tooltip("corr:Q", title="상관계수"), alt.Tooltip("n:Q", title="주 수")])
            st.altair_chart(chart(bars, 230), use_container_width=True)
            best = max(ll[1:], key=lambda r: r["corr"]) if len(ll) > 1 else None
            msg = (f'검색량 변화가 <b>{best["lag"]}주 뒤</b> 주가와 가장 강하게 같은 방향(상관 {best["corr"]})'
                   if best and best["corr"] >= 0.1 else "검색량이 주가를 뚜렷하게 앞서는 신호는 아직 약해요")
            st.markdown(f'<div class="caption">{msg}. 0.1 미만은 사실상 관계 없음, 0.3 이상이면 의미 있게 봅니다.</div>',
                        unsafe_allow_html=True)
        else:
            st.markdown('<div class="empty">비교할 기간이 아직 부족해요.</div>', unsafe_allow_html=True)

    # --- 검색량 vs 매출 ---
    st.write("")
    with card("rev"):
        ctitle("💰", "검색량이 매출로 이어졌나?", "막대: 분기 매출(억원) · 선: 분기 평균 검색량")
        qt = analysis.quarterly_traffic(trend)
        rows = [{"분기": q["period"], "매출": (q["revenue"] or 0) / 1e8, "검색량": qt.get(q["period"]),
                 "YoY": q.get("revenue_yoy")} for q in quarters if q.get("revenue") is not None]
        rows = [r for r in rows if r["검색량"] is not None]
        if rows:
            df = pd.DataFrame(rows)
            xq = alt.X("분기:N", sort=None, title=None, axis=alt.Axis(labelAngle=0, **AX))
            bars = alt.Chart(df).mark_bar(color=GREEN2, cornerRadiusTopLeft=3, cornerRadiusTopRight=3, size=22).encode(
                x=xq, y=alt.Y("매출:Q", title="매출(억원)", axis=alt.Axis(format=",.0f", **AX)),
                tooltip=["분기", alt.Tooltip("매출:Q", format=",.0f", title="매출(억원)"),
                         alt.Tooltip("YoY:Q", title="매출 YoY %")])
            ln = alt.Chart(df).mark_line(color=GREEN, strokeWidth=2.2, point=alt.OverlayMarkDef(color=GREEN, size=40)).encode(
                x=xq, y=alt.Y("검색량:Q", title="평균 검색량", axis=alt.Axis(orient="right", **AX)),
                tooltip=["분기", alt.Tooltip("검색량:Q", title="평균 검색량")])
            st.altair_chart(chart(alt.layer(bars, ln).resolve_scale(y="independent"), 280), use_container_width=True)
            if len(df) >= 6:
                c = df["검색량"].corr(df["매출"])
                st.markdown(f'<div class="caption">분기 평균 검색량과 매출의 상관계수 <b>{c:.2f}</b> '
                            f"(분기 {len(df)}개). 1에 가까울수록 검색이 늘 때 매출도 함께 늘었다는 뜻이에요.</div>",
                            unsafe_allow_html=True)
        else:
            st.markdown('<div class="empty">실적 또는 검색량 데이터가 아직 부족해요.</div>', unsafe_allow_html=True)

    # --- 검색량 vs 수출 (관세청) ---
    st.write("")
    with card("exp"):
        links = s.get("exports") or []
        if not links:
            ctitle("📦", "검색량이 수출로 이어졌나?", "관세청 월별 수출")
            st.markdown('<div class="empty">이 종목에 딱 맞는 수출 품목 코드가 없어 연결하지 않았어요.</div>',
                        unsafe_allow_html=True)
        for link in links[:1]:
            hs, label = link["hs"], link.get("label", link["hs"])
            ctitle("📦", "검색량이 수출로 이어졌나?",
                   f"관세청 월별 수출 · {esc(label)} (HS {esc(hs)}) · 회사가 아닌 <b>품목 전체</b> 수출입니다")
            ex = analysis.export_yoy(db.get_exports(hs))
            if not ex:
                st.markdown('<div class="empty">수출 데이터를 아직 받지 못했어요.</div>', unsafe_allow_html=True)
                continue
            last = ex[-1]
            last3 = ex[-3:]
            prev3 = [next((r for r in ex if r["ym"] == f"{int(x['ym'][:4]) - 1}{x['ym'][4:]}"), None) for x in last3]
            yoy3 = (sum(x["usd"] for x in last3) / sum(x["usd"] for x in prev3) - 1) * 100 if all(prev3) else None
            countries = db.get_export_countries(hs, last["ym"])
            top = countries[0] if countries else None
            ym_txt = f'{last["ym"][:4]}.{last["ym"][4:]}'
            share = f'비중 {top["usd"] / last["usd"] * 100:.0f}%' if top else ""
            st.markdown(
                '<div class="mini">'
                f'<div><div class="l">{ym_txt} 수출액</div><div class="v">${last["usd"] / 1e6:,.1f}M</div>'
                f'<div class="n">전년 같은 달 대비 {pct(last["yoy"])}</div></div>'
                f'<div><div class="l">최근 3개월 합계</div><div class="v">${sum(x["usd"] for x in last3) / 1e6:,.1f}M</div>'
                f'<div class="n">전년 대비 {pct(yoy3)}</div></div>'
                f'<div><div class="l">1위 수출국 ({ym_txt})</div><div class="v">{esc(top["cnty_name"]) if top else "—"}</div>'
                f'<div class="n dim">{share}</div></div>'
                '</div>', unsafe_allow_html=True)

            mt = analysis.monthly_traffic(trend)
            df = pd.DataFrame([{"월": pd.Timestamp(f'{r["ym"][:4]}-{r["ym"][4:]}-01'), "수출": r["usd"] / 1e6,
                                "검색량": mt.get(r["ym"]), "YoY": r["yoy"]} for r in ex])
            left_, right_ = st.columns([8, 4], gap="medium")
            with left_:
                xm = alt.X("월:T", title=None, axis=alt.Axis(format="%y.%m", tickCount=10, **AX))
                bars = alt.Chart(df).mark_bar(color=GREEN2, cornerRadiusTopLeft=2, cornerRadiusTopRight=2).encode(
                    x=xm, y=alt.Y("수출:Q", title="수출($M)", axis=alt.Axis(format=",.0f", **AX)),
                    tooltip=[alt.Tooltip("월:T", format="%Y-%m"), alt.Tooltip("수출:Q", title="수출 $M", format=",.1f"),
                             alt.Tooltip("YoY:Q", title="전년比 %")])
                ln = alt.Chart(df.dropna(subset=["검색량"])).mark_line(color=GREEN, strokeWidth=2.2,
                                                                     point=alt.OverlayMarkDef(color=GREEN, size=22)).encode(
                    x=xm, y=alt.Y("검색량:Q", title="월평균 검색량", axis=alt.Axis(orient="right", **AX)),
                    tooltip=[alt.Tooltip("월:T", format="%Y-%m"), alt.Tooltip("검색량:Q", title="월평균 검색량")])
                st.altair_chart(chart(alt.layer(bars, ln).resolve_scale(y="independent"), 270),
                                use_container_width=True)
            with right_:
                if countries:
                    trs = "".join(f'<tr><td>{esc(c["cnty_name"])}</td><td class="r">${c["usd"] / 1e6:,.1f}M</td>'
                                  f'<td class="r">{c["usd"] / last["usd"] * 100:.0f}%</td></tr>' for c in countries[:6])
                    st.markdown(f'<div class="tw"><table class="grid"><tr><th>{ym_txt} 수출국</th><th class="r">금액</th>'
                                f'<th class="r">비중</th></tr>{trs}</table></div>', unsafe_allow_html=True)
            c0 = analysis.traffic_export_corr(trend, ex, 0)
            c1 = analysis.traffic_export_corr(trend, ex, 1)
            if c0 is not None:
                lead = (f"검색량 변화가 <b>한 달 뒤</b> 수출 변화와 더 잘 맞아요(상관 {c1})" if c1 is not None and c1 > c0 and c1 >= 0.1
                        else f"같은 달 검색량·수출 변화의 상관계수 <b>{c0}</b>")
                st.markdown(f'<div class="caption">막대: 월별 수출액 · 선: 월평균 검색량. {lead}. '
                            "품목 전체 수출이라 경쟁사 몫도 섞여 있어요(예: 라면 = 삼양 + 농심 + 기타).</div>",
                            unsafe_allow_html=True)

    # --- 공시 · 알림 ---
    st.write("")
    with card("more"):
        t_disc, t_alert = st.tabs(["공시", "알림 기록"])
        with t_disc:
            disc = db.recent_disclosures(sid, limit=30)
            if disc:
                rows = []
                for d in disc[:15]:
                    badge = '<span class="badge red">신사업</span> ' if d["is_new_biz"] else ""
                    url = f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={d['rcept_no']}"
                    rows.append(f'<a class="item" href="{esc(url)}" target="_blank"><div class="t">{badge}'
                                f'{esc(d["report_nm"])}</div><div class="m">DART · {ymd(d["rcept_dt"])}</div></a>')
                st.markdown('<div class="list">' + "".join(rows) + "</div>", unsafe_allow_html=True)
            else:
                st.markdown('<div class="empty">최근 공시가 없어요.</div>', unsafe_allow_html=True)
        with t_alert:
            al = [a for a in db.recent_alerts(limit=200) if a["stock_id"] == sid][:15]
            kinds = {"trend": "검색량 급증", "news_spike": "뉴스량 급증", "new_biz_news": "신사업 뉴스", "dart": "공시"}
            if al:
                rows = []
                for a in al:
                    lines = (a["message"] or "").split("\n")
                    body = lines[1] if a["kind"] in ("trend", "news_spike") and len(lines) > 1 else lines[0]
                    rows.append(f'<a class="item"><div class="t"><span class="badge">{kinds.get(a["kind"], a["kind"])}</span> '
                                f'{esc(body.replace("• ", ""))}</div><div class="m">{ago(a["created_at"], now)}</div></a>')
                st.markdown('<div class="list">' + "".join(rows) + "</div>", unsafe_allow_html=True)
            else:
                st.markdown('<div class="empty">아직 알림이 없어요.</div>', unsafe_allow_html=True)


if stock:
    stock_page(stock)
else:
    overview()

if st.session_state.pop("_scroll_top", False):
    import streamlit.components.v1 as components
    components.html("<script>const m = window.parent.document.querySelector('[data-testid=\"stMain\"]')"
                    " || window.parent.document.querySelector('section.main'); if (m) m.scrollTo({top: 0});"
                    " window.parent.scrollTo({top: 0});</script>", height=0)

st.markdown('<div class="caption" style="text-align:center;margin-top:28px">'
            "데이터: 네이버 데이터랩·뉴스(NAVER API HUB), 네이버 증권 시세, DART 전자공시 · 투자 판단의 참고용입니다</div>",
            unsafe_allow_html=True)
