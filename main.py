"""주식 트래픽 레이더.

사용법:
  python main.py add 에코프로 --keywords "에코프로,에코프로 주가"
  python main.py list
  python main.py remove 에코프로
  python main.py run-once        # 모든 수집을 한 번 실행
  python main.py start           # 스케줄러 상시 실행
  python main.py sync            # stocks.json 목록에 맞춰 종목 맞추기
"""
import argparse
import json
import time
import traceback
from datetime import date, datetime, timedelta
from urllib.parse import quote, quote_plus

import config
import db
import detector
import notifier
from collectors import customs, dart, naver_news, naver_trend, price, youtube


ERRORS = []  # 이번 실행에서 실패한 작업 (run_once 가 DB에 기록)


def hide_secrets(text):
    """오류 메시지에 API 키가 섞여 있으면 가립니다 (DB는 공개 사이트로 나가므로).
    요청 주소에 들어간 키는 URL 인코딩된 모양이라 그 형태도 함께 가립니다."""
    for key in (config.NAVER_CLIENT_ID, config.NAVER_CLIENT_SECRET, config.DART_API_KEY, config.DATA_GO_KR_KEY,
                config.YOUTUBE_API_KEY):
        if key and len(key) >= 6:
            for form in {key, quote(key, safe=""), quote_plus(key)}:
                text = text.replace(form, "***")
    return text


def safe(job):
    """한 종목/한 소스가 실패해도 나머지는 계속 돌도록 감쌉니다."""
    def wrapper(*a, **kw):
        try:
            return job(*a, **kw)
        except Exception as e:
            print(f"[{datetime.now():%H:%M:%S}] {job.__name__} 실패")
            traceback.print_exc()
            ERRORS.append(hide_secrets(f"{job.__name__}: {type(e).__name__}: {e}")[:500])
    wrapper.__name__ = job.__name__
    return wrapper


# ---------------- 작업 ----------------
def per_stock(fn):
    """종목마다 따로 실행해서, 한 종목이 실패해도 다른 종목은 계속 수집합니다."""
    def job(*a, **kw):
        for s in db.list_stocks():
            try:
                fn(s, *a, **kw)
            except Exception as e:
                print(f"[{datetime.now():%H:%M:%S}] {fn.__name__} 실패: {s['name']}")
                traceback.print_exc()
                ERRORS.append(hide_secrets(f"{fn.__name__}({s['name']}): {type(e).__name__}: {e}")[:300])
    job.__name__ = fn.__name__
    return job


def due(key, hours):
    """마지막 실행 후 hours 시간이 지났으면 True (불필요한 API 호출 줄이기)."""
    last = db.get_meta(f"done:{key}")
    return not last or datetime.now() - datetime.fromisoformat(last) >= timedelta(hours=hours)


def mark_done(key):
    db.set_meta(f"done:{key}", datetime.now().isoformat(timespec="seconds"))


@per_stock
def job_trend(s):
    points = naver_trend.fetch_trend(s["name"], s["keywords"])
    if not points:
        return
    db.replace_trend(s["id"], points)
    hit = detector.detect_trend_spike(points)
    if hit:
        change = f"+{hit['change_pct']}%" if hit["change_pct"] is not None else "급등"
        msg = (f"📈 [{s['name']}] 네이버 검색량 급증\n"
               f"{hit['date']} 지수 {hit['latest']:.0f} (최근 {config.TREND_BASELINE_DAYS}일 평균 "
               f"{hit['mean']}, {change})")
        if db.record_alert(f"trend:{s['id']}:{hit['date']}", s["id"], "trend", msg):
            notifier.send(msg)


@per_stock
def job_news(s, pages=1):
    items = naver_news.fetch_news(s["name"], pages=pages)
    new = db.insert_news(s["id"], items)

    # 1) 뉴스량 급증
    since = (datetime.now() - timedelta(days=config.NEWS_BASELINE_DAYS + 1)).strftime("%Y-%m-%d %H:%M:%S")
    hit = detector.detect_news_spike(db.news_counts(s["id"], since))
    if hit:
        msg = (f"📰 [{s['name']}] 뉴스량 급증\n최근 24시간 {hit['recent_24h']}건 "
               f"(평소 하루 {hit['daily_avg']}건, {hit['ratio']}배)")
        if db.record_alert(f"newsspike:{s['id']}:{datetime.now():%Y-%m-%d}", s["id"], "news_spike", msg):
            notifier.send(msg)

    # 2) 신사업 관련 키워드가 들어간 새 기사 (종목별로 묶어서 한 번에)
    lines = []
    for it in new:
        if it["is_new_biz"] and db.record_alert(f"news:{it['link']}", s["id"], "new_biz_news", it["title"]):
            lines.append(f"• {it['title']}\n  {it['link']}")
    if lines:
        notifier.send(f"🆕 [{s['name']}] 신사업 관련 뉴스 {len(lines)}건\n" + "\n".join(lines[:10]))


@per_stock
def job_dart(s):
    if not s["corp_code"]:
        return
    first = not db.recent_disclosures(s["id"], limit=1)  # 처음이면 90일치를 채움
    new = db.insert_disclosures(s["id"], dart.fetch_disclosures(s["corp_code"], days=90 if first else None))
    if first:
        return  # 과거 공시로 알림 폭탄이 가지 않게 첫 수집은 알림 생략
    for it in new:
        if not (it["is_new_biz"] or config.DART_ALERT_ALL):
            continue
        icon = "🚨" if it["is_new_biz"] else "📄"
        msg = f"{icon} [{s['name']}] 공시: {it['report_nm']}\n{dart.VIEW_URL.format(it['rcept_no'])}"
        if db.record_alert(f"dart:{it['rcept_no']}", s["id"], "dart", msg):
            notifier.send(msg)


@per_stock
def job_price(s):
    if not s["stock_code"]:
        return
    last = db.last_price_date(s["id"])
    since = (date.fromisoformat(last) - timedelta(days=7)) if last else None  # 처음엔 약 3년치
    db.upsert_prices(s["id"], price.fetch_prices(s["stock_code"], since=since))


@per_stock
def job_financials(s):
    """DART 분기 실적. 이미 받은 보고서는 건너뛰고, 아직 안 나온 보고서만 다시 확인합니다."""
    if not s["corp_code"]:
        return
    have = {(r["year"], r["reprt"]) for r in db.get_financials(s["id"])}
    this_year = date.today().year
    for year in range(this_year - config.FIN_YEARS, this_year + 1):
        for reprt in dart.REPORTS:
            if (year, reprt) in have:
                continue
            fin = dart.fetch_financials(s["corp_code"], year, reprt)
            if fin:
                db.upsert_financials(s["id"], year, reprt, fin["revenue"], fin["op_income"], fin["net_income"])
            time.sleep(0.1)


def export_months_wanted(today=None):
    """받아야 할 달 목록 'YYYYMM' (EXPORT_MONTHS 달 전 ~ 지난달)."""
    today = today or date.today()
    y, m = today.year, today.month
    out = []
    for _ in range(config.EXPORT_MONTHS):
        m -= 1
        if m == 0:
            y, m = y - 1, 12
        out.append(f"{y}{m:02d}")
    return sorted(out)


def exports_missing():
    """연결된 품목 중 빠진 달이 있으면 True (아직 발표 전일 수 있는 지난달은 제외)."""
    if not config.DATA_GO_KR_KEY:
        return False
    months = export_months_wanted()[:-1]
    codes = {e["hs"] for s in db.list_stocks() for e in s.get("exports", [])}
    return any(set(months) - db.export_months(hs) for hs in codes)


def job_exports(max_calls=200, budget_sec=420):
    """관세청 월별 수출. 여러 종목이 같은 품목을 쓰면 한 번만 받습니다.
    아직 없는 달 + 최근 2달(정정 반영)만 요청합니다. 다 받았으면 True (못 받은 달은 다음 실행 때 이어서)."""
    if not config.DATA_GO_KR_KEY:
        return True
    codes = sorted({e["hs"] for s in db.list_stocks() for e in s.get("exports", [])})
    months = export_months_wanted()
    calls, started, complete = 0, time.time(), True
    for hs in codes:
        have = db.export_months(hs)
        todo = [ym for ym in months if ym not in have] + [ym for ym in months[-2:] if ym in have]
        fails = 0
        for ym in todo:
            if calls >= max_calls or time.time() - started > budget_sec:
                return False  # 시간·호출 한도 — 나머지는 다음 실행에
            calls += 1
            try:
                data = customs.fetch_month(hs, ym)
            except Exception as e:
                complete = False
                fails += 1
                ERRORS.append(hide_secrets(f"job_exports({hs} {ym}): {type(e).__name__}: {e}")[:200])
                if fails >= 3:
                    break  # 이 품목은 서버 상태가 안 좋음 — 다음 실행 때 다시
                continue
            if data:
                db.save_export_month(hs, ym, data)
            time.sleep(0.2)
    return complete


def youtube_missing():
    """받아야 할 날 중 빠진 날이 있으면 True."""
    if not config.YOUTUBE_API_KEY:
        return False
    wanted = {d.isoformat() for d in youtube.days_wanted()}
    return any(wanted - db.youtube_dates(s["id"]) for s in db.list_stocks())


def job_youtube():
    """유튜브 하루치 영상 수·조회수. 어제부터 거꾸로 빠진 날만 채우고, 하루 검색 상한을 지킵니다.
    할당량은 미국 서부 자정에 초기화되지만 단순하게 한국 날짜로 셉니다(상한을 여유 있게 둠)."""
    if not config.YOUTUBE_API_KEY:
        return
    counter = f"yt_searches:{datetime.now(youtube.KST):%Y-%m-%d}"
    used = int(db.get_meta(counter) or 0)
    stocks = db.list_stocks()
    for day in youtube.days_wanted():  # 최근 날짜를 모든 종목에 먼저 채움
        for s in stocks:
            if day.isoformat() in db.youtube_dates(s["id"]):
                continue
            if used + youtube.MAX_PAGES > config.YOUTUBE_DAILY_SEARCHES:
                return  # 오늘 몫을 다 씀 — 나머지는 내일
            try:
                summary, n = youtube.fetch_day(s["yt_keywords"] or s["keywords"], day)
            except Exception as e:
                ERRORS.append(hide_secrets(f"job_youtube({s['name']} {day}): {type(e).__name__}: {e}")[:200])
                if "quotaExceeded" in str(e) or "keyInvalid" in str(e) or "403" in str(e):
                    db.set_meta(counter, str(config.YOUTUBE_DAILY_SEARCHES))  # 오늘은 그만
                    return
                continue
            used += n
            db.set_meta(counter, str(used))
            db.save_youtube_day(s["id"], day.isoformat(), summary)


def run_once(news_pages=1, force=False):
    ERRORS.clear()
    if force or due("trend", config.TREND_REFRESH_HOURS):  # 데이터랩은 일 단위라 자주 받을 필요 없음
        job_trend()
        mark_done("trend")
    job_news(pages=news_pages)
    job_dart()
    job_price()
    if force or due("financials", 24):
        job_financials()
        mark_done("financials")
    if force or due("exports", 12) or exports_missing():  # 월 단위라 하루 두 번 + 빠진 달이 있으면 매번
        if job_exports():  # 못 받은 달이 있으면 표시하지 않아 30분 뒤 다시 시도
            mark_done("exports")
    if youtube_missing():  # 하루치가 끝난 뒤 한 번 (빠진 날이 없으면 API 를 부르지 않음)
        job_youtube()
    db.set_meta("last_run", f"{datetime.now():%Y-%m-%d %H:%M}")
    db.set_meta("last_errors", "\n".join(ERRORS))
    return not ERRORS


# ---------------- 종목 관리 ----------------
def add_stock(name, keywords=None, code=None, category="", position=0):
    """code(6자리 종목코드)가 있으면 그걸로 DART 기업을 찾고, 화면 이름은 name 을 씁니다."""
    keywords = keywords or [name]
    corp = None
    if config.DART_API_KEY:
        try:
            corp = dart.find_corp(code or name)
        except Exception as e:
            print(f"DART 기업코드 조회 실패: {e}")
    display = name if code else (corp["corp_name"] if corp else name)
    db.add_stock(display, keywords, corp["stock_code"] if corp else code,
                 corp["corp_code"] if corp else None, category, position)
    return corp


def load_stock_file(path="stocks.json"):
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    out = []
    for i, w in enumerate(raw):
        name = w["name"].strip()
        out.append({"name": name, "code": (w.get("code") or "").strip() or None,
                    "category": (w.get("category") or "").strip(),
                    "keywords": w.get("keywords") or [name], "position": i,
                    "exports": w.get("exports") or [],
                    "yt_keywords": w.get("yt_keywords") or []})
    return out


def sync_stocks(path="stocks.json"):
    """stocks.json 목록에 맞춰 관심 종목을 추가/수정/삭제합니다 (클라우드 자동 수집용)."""
    wanted = load_stock_file(path)

    def same(stock, w):
        return bool(w["code"] and stock["stock_code"] == w["code"]) or w["name"] in (stock["name"], stock["stock_code"])

    for w in wanted:
        match = next((s for s in db.list_stocks() if same(s, w)), None)
        if match is None:
            add_stock(w["name"], w["keywords"], w["code"], w["category"], w["position"])
            print(f"추가됨: [{w['category']}] {w['name']}")
            match = next(s for s in db.list_stocks() if same(s, w))
        changes = {k: w[k] for k in ("keywords", "category", "position", "exports", "yt_keywords")
                   if match.get(k) != w[k]}
        if w["code"] and match["name"] != w["name"]:
            changes["name"] = w["name"]
        # 유튜브 검색어가 바뀌면(yt_keywords 가 없을 땐 keywords) 예전 숫자와 비교가 안 되므로 다시 받음
        if (match.get("yt_keywords") or match["keywords"]) != (w["yt_keywords"] or w["keywords"]):
            db.clear_youtube(match["id"])
        if changes:
            db.update_stock(match["id"], **changes)
    for s in db.list_stocks():
        if not any(same(s, w) for w in wanted):
            db.remove_stock(s["name"])
            print(f"삭제됨: {s['name']}")


def start():
    from apscheduler.schedulers.blocking import BlockingScheduler
    sched = BlockingScheduler(timezone="Asia/Seoul")
    sched.add_job(job_news, "interval", minutes=30, next_run_time=datetime.now())
    sched.add_job(job_dart, "cron", day_of_week="mon-fri", hour="7-20", minute="*/10")
    sched.add_job(job_trend, "cron", hour="9,15", minute=5)  # 데이터랩은 일 단위라 하루 2번이면 충분
    sched.add_job(job_price, "cron", day_of_week="mon-fri", hour="9-16", minute="*/30")
    sched.add_job(job_financials, "cron", hour=8, minute=0)
    sched.add_job(job_youtube, "cron", hour="1,13", minute=20)  # 어제치는 새벽에, 못 받은 날은 낮에 이어서
    print("스케줄러 시작 (Ctrl+C로 종료)")
    sched.start()


def main():
    db.init_db()
    p = argparse.ArgumentParser(description="국내 주식 트래픽 레이더")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add"); a.add_argument("name"); a.add_argument("--keywords", default="")
    r = sub.add_parser("remove"); r.add_argument("name")
    sub.add_parser("list")
    sub.add_parser("sync", help="stocks.json 목록에 맞춰 종목 추가/삭제")
    o = sub.add_parser("run-once"); o.add_argument("--news-pages", type=int, default=1)
    o.add_argument("--force", action="store_true", help="검색량·재무도 주기와 상관없이 지금 받기")
    sub.add_parser("start")
    args = p.parse_args()

    if args.cmd == "add":
        kws = [k.strip() for k in args.keywords.split(",") if k.strip()]
        corp = add_stock(args.name, kws)
        print(f"추가됨: {args.name}" + (f" (종목코드 {corp['stock_code']}, DART {corp['corp_code']})" if corp
                                      else " (DART 기업코드를 찾지 못해 공시 추적은 빠집니다)"))
    elif args.cmd == "remove":
        print("삭제됨" if db.remove_stock(args.name) else "없는 종목입니다")
    elif args.cmd == "list":
        for s in db.list_stocks():
            print(f"- {s['name']} [{s['stock_code'] or '-'}] 키워드: {', '.join(s['keywords'])}")
    elif args.cmd == "sync":
        sync_stocks()
    elif args.cmd == "run-once":
        if not run_once(news_pages=args.news_pages, force=args.force):
            raise SystemExit("일부 수집 실패: " + " | ".join(ERRORS))
    elif args.cmd == "start":
        start()


if __name__ == "__main__":
    main()
