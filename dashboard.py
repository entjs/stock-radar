"""웹 대시보드:  streamlit run dashboard.py

API 키가 없으면(= 공개 사이트) 읽기 전용으로 동작합니다.
GitHub Actions 가 30분마다 모은 데이터(DATA_URL)를 받아와 보여 주고, 5분마다 새로고침합니다.
"""
import os
import tempfile
import time
import urllib.request

import pandas as pd
import streamlit as st

import config
import db
import detector
import main as radar

st.set_page_config(page_title="주식 트래픽 레이더", page_icon="📡", layout="wide")

PUBLIC = not config.NAVER_CLIENT_ID  # 키가 없으면 수집 버튼을 숨긴 공개용 화면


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

# ---------- 사이드바: 종목 관리 ----------
with st.sidebar:
    st.header("관심 종목")
    stocks = db.list_stocks()
    last_run = db.get_meta("last_run")
    if PUBLIC:
        st.caption("30분마다 자동으로 수집합니다.")
        st.metric("마지막 수집", last_run or "-")
        if db.get_meta("last_errors"):
            st.warning("마지막 수집에서 일부 데이터를 받지 못했습니다.")
        for s in stocks:
            st.markdown(f"- {s['name']}")
    else:
        with st.form("add", clear_on_submit=True):
            name = st.text_input("종목명", placeholder="예: 에코프로")
            kws = st.text_input("검색 키워드 (쉼표 구분, 비우면 종목명)", placeholder="에코프로, 에코프로 주가")
            if st.form_submit_button("종목 추가") and name.strip():
                corp = radar.add_stock(name.strip(), [k.strip() for k in kws.split(",") if k.strip()])
                st.success(f"{name} 추가됨" + ("" if corp else " (공시 추적 제외: DART 코드 없음)"))
                stocks = db.list_stocks()

        if st.button("지금 수집 실행", use_container_width=True, disabled=not stocks):
            with st.spinner("수집 중…"):
                radar.run_once()
            st.success("수집 완료")
        st.caption(f"마지막 수집: {last_run or '-'}")

if not stocks:
    st.title("주식 트래픽 레이더")
    st.info("왼쪽에서 추적할 종목을 추가하세요. 추가 후 ‘지금 수집 실행’을 누르면 데이터가 채워집니다.")
    st.stop()

# ---------- 본문 ----------
names = [s["name"] for s in stocks]
sel = st.selectbox("종목", names)
stock = next(s for s in stocks if s["name"] == sel)
sid = stock["id"]

c1, c2 = st.columns([3, 2])
with c1:
    st.subheader("네이버 검색량 (상대지수)")
    trend = db.get_trend(sid)
    if trend:
        df = pd.DataFrame(trend).set_index("date")
        df["28일 평균"] = df["ratio"].rolling(28).mean()
        st.line_chart(df.rename(columns={"ratio": "검색량"}))
    else:
        st.caption("아직 수집된 검색량이 없습니다.")

    st.subheader("일별 뉴스 건수")
    news = db.recent_news(sid, limit=1000)
    counts = detector.daily_counts([n["pub_date"] for n in news])
    if counts:
        st.bar_chart(pd.Series(counts, name="기사 수"))
    else:
        st.caption("아직 수집된 뉴스가 없습니다.")

with c2:
    st.subheader("최근 공시")
    disc = db.recent_disclosures(sid)
    if disc:
        for d in disc:
            mark = "🚨 " if d["is_new_biz"] else ""
            st.markdown(f"{mark}[{d['report_nm']}](https://dart.fss.or.kr/dsaf001/main.do?rcpNo={d['rcept_no']}) "
                        f"<small>{d['rcept_dt']}</small>", unsafe_allow_html=True)
    else:
        st.caption("공시 없음" if stock["corp_code"] else "DART 코드가 없어 공시를 추적하지 않습니다.")

    st.subheader("최근 뉴스")
    only_biz = st.toggle("신사업 관련만 보기")
    shown = [n for n in news if n["is_new_biz"]] if only_biz else news
    for n in shown[:20]:
        mark = "🆕 " if n["is_new_biz"] else ""
        st.markdown(f"{mark}[{n['title']}]({n['link']}) <small>{n['pub_date'][5:16]}</small>",
                    unsafe_allow_html=True)

st.divider()
st.subheader("알림 기록")
alerts = db.recent_alerts()
if alerts:
    st.dataframe(pd.DataFrame(alerts)[["created_at", "name", "kind", "message"]]
                 .rename(columns={"created_at": "시각", "name": "종목", "kind": "유형", "message": "내용"}),
                 use_container_width=True, hide_index=True)
else:
    st.caption("아직 보낸 알림이 없습니다.")
