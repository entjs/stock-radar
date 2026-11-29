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
import traceback
from datetime import datetime, timedelta

import config
import db
import detector
import notifier
from collectors import dart, naver_news, naver_trend


ERRORS = []  # 이번 실행에서 실패한 작업 (run_once 가 DB에 기록)


def hide_secrets(text):
    """오류 메시지에 API 키가 섞여 있으면 가립니다 (DB는 공개 사이트로 나가므로)."""
    for key in (config.NAVER_CLIENT_ID, config.NAVER_CLIENT_SECRET, config.DART_API_KEY):
        if key and len(key) >= 6:
            text = text.replace(key, "***")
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
@safe
def job_trend():
    for s in db.list_stocks():
        points = naver_trend.fetch_trend(s["name"], s["keywords"])
        if not points:
            continue
        db.replace_trend(s["id"], points)
        hit = detector.detect_trend_spike(points)
        if hit:
            change = f"+{hit['change_pct']}%" if hit["change_pct"] is not None else "급등"
            msg = (f"📈 [{s['name']}] 네이버 검색량 급증\n"
                   f"{hit['date']} 지수 {hit['latest']:.0f} (최근 {config.TREND_BASELINE_DAYS}일 평균 "
                   f"{hit['mean']}, {change})")
            if db.record_alert(f"trend:{s['id']}:{hit['date']}", s["id"], "trend", msg):
                notifier.send(msg)


@safe
def job_news(pages=1):
    for s in db.list_stocks():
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


@safe
def job_dart():
    for s in db.list_stocks():
        if not s["corp_code"]:
            continue
        new = db.insert_disclosures(s["id"], dart.fetch_disclosures(s["corp_code"]))
        for it in new:
            if not (it["is_new_biz"] or config.DART_ALERT_ALL):
                continue
            icon = "🚨" if it["is_new_biz"] else "📄"
            msg = f"{icon} [{s['name']}] 공시: {it['report_nm']}\n{dart.VIEW_URL.format(it['rcept_no'])}"
            if db.record_alert(f"dart:{it['rcept_no']}", s["id"], "dart", msg):
                notifier.send(msg)


def run_once(news_pages=1):
    ERRORS.clear()
    job_trend()
    job_news(pages=news_pages)
    job_dart()
    db.set_meta("last_run", f"{datetime.now():%Y-%m-%d %H:%M}")
    db.set_meta("last_errors", "\n".join(ERRORS))
    return not ERRORS


# ---------------- 종목 관리 ----------------
def add_stock(name, keywords=None):
    keywords = keywords or [name]
    corp = None
    if config.DART_API_KEY:
        try:
            corp = dart.find_corp(name)
        except Exception as e:
            print(f"DART 기업코드 조회 실패: {e}")
    db.add_stock(corp["corp_name"] if corp else name, keywords,
                 corp["stock_code"] if corp else None, corp["corp_code"] if corp else None)
    return corp


def sync_stocks(path="stocks.json"):
    """stocks.json 목록에 맞춰 관심 종목을 추가/삭제합니다 (클라우드 자동 수집용)."""
    with open(path, encoding="utf-8") as f:
        wanted = [{"name": w["name"].strip(), "keywords": w.get("keywords") or [w["name"].strip()]}
                  for w in json.load(f)]

    def same(stock, name):
        return name in (stock["name"], stock["stock_code"])

    for w in wanted:
        match = next((s for s in db.list_stocks() if same(s, w["name"])), None)
        if match is None:
            add_stock(w["name"], w["keywords"])
            print(f"추가됨: {w['name']}")
        elif match["keywords"] != w["keywords"]:
            db.set_keywords(match["id"], w["keywords"])
    for s in db.list_stocks():
        if not any(same(s, w["name"]) for w in wanted):
            db.remove_stock(s["name"])
            print(f"삭제됨: {s['name']}")


def start():
    from apscheduler.schedulers.blocking import BlockingScheduler
    sched = BlockingScheduler(timezone="Asia/Seoul")
    sched.add_job(job_news, "interval", minutes=30, next_run_time=datetime.now())
    sched.add_job(job_dart, "cron", day_of_week="mon-fri", hour="7-20", minute="*/10")
    sched.add_job(job_trend, "cron", hour="9,15", minute=5)  # 데이터랩은 일 단위라 하루 2번이면 충분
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
        if not run_once(news_pages=args.news_pages):
            raise SystemExit("일부 수집 실패: " + " | ".join(ERRORS))
    elif args.cmd == "start":
        start()


if __name__ == "__main__":
    main()
