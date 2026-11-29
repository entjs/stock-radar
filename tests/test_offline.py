"""API 키 없이 돌아가는 테스트:  pytest -q"""
import os
import sys
from datetime import datetime, timedelta, date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
import db
import detector
import main as radar
from collectors import naver_news, naver_trend, dart


def series(values):
    start = date(2026, 1, 1)
    return [{"period": (start + timedelta(days=i)).isoformat(), "ratio": v} for i, v in enumerate(values)]


def test_trend_spike_detected():
    s = series([20, 22, 19, 21, 20, 23, 18] * 4 + [80])
    hit = detector.detect_trend_spike(s)
    assert hit and hit["change_pct"] > 200


def test_trend_normal_day_ignored():
    assert detector.detect_trend_spike(series([20, 22, 19, 21, 20, 23, 18] * 4 + [24])) is None


def test_trend_low_level_noise_ignored():
    assert detector.detect_trend_spike(series([0] * 28 + [5])) is None


def test_news_spike():
    now = datetime(2026, 11, 30, 12)
    fmt = "%Y-%m-%d %H:%M:%S"
    base = [(now - timedelta(days=d, hours=30)).strftime(fmt) for d in range(7) for _ in range(2)]
    recent = [(now - timedelta(hours=h % 20)).strftime(fmt) for h in range(25)]
    assert detector.detect_news_spike(base + recent, now=now)
    assert detector.detect_news_spike(base + recent[:3], now=now) is None


def test_news_parsing():
    items = naver_news.parse_items([{
        "title": "<b>에코프로</b>, 美 배터리 업체와 공급계약 &quot;체결&quot;",
        "originallink": "https://example.com/a", "link": "https://n.news.naver.com/a",
        "description": "설명", "pubDate": "Mon, 30 Nov 2026 09:15:00 +0900",
    }])
    assert items[0]["title"] == '에코프로, 美 배터리 업체와 공급계약 "체결"'
    assert items[0]["pub_date"] == "2026-11-30 09:15:00"
    assert items[0]["is_new_biz"]


def test_fill_missing_days():
    pts = naver_trend.fill_missing_days(
        [{"period": "2026-11-01", "ratio": 10}, {"period": "2026-11-04", "ratio": 50}],
        date(2026, 11, 1), date(2026, 11, 6))
    assert [p["ratio"] for p in pts] == [10, 0, 0, 50]


def test_dart_keyword():
    assert dart.is_new_business("단일판매ㆍ공급계약체결")
    assert not dart.is_new_business("임원ㆍ주요주주특정증권등소유상황보고서")


def test_end_to_end_with_fake_apis(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(config, "DART_API_KEY", "")
    db.init_db()
    db.add_stock("테스트전자", ["테스트전자"], "000000", "00000001")

    monkeypatch.setattr(naver_trend, "fetch_trend",
                        lambda n, k: series([20, 22, 19, 21, 20, 23, 18] * 4 + [90]))
    now = datetime.now()
    fake_news = [{"link": f"https://ex.com/{i}", "title": "테스트전자 로봇 신사업 진출" if i == 0 else "기사",
                  "description": "", "pub_date": (now - timedelta(minutes=i)).strftime("%Y-%m-%d %H:%M:%S"),
                  "is_new_biz": i == 0} for i in range(15)]
    monkeypatch.setattr(naver_news, "fetch_news", lambda q, pages=1: fake_news)
    monkeypatch.setattr(dart, "fetch_disclosures", lambda c: [
        {"rcept_no": "20261130000001", "report_nm": "단일판매ㆍ공급계약체결", "rcept_dt": "20261130", "is_new_biz": True}])

    sent = []
    monkeypatch.setattr(radar.notifier, "send", sent.append)
    radar.run_once()
    kinds = {a["kind"] for a in db.recent_alerts()}
    assert kinds == {"trend", "news_spike", "new_biz_news", "dart"}
    n = len(sent)
    radar.run_once()          # 두 번 돌려도 같은 알림은 다시 안 보냄
    assert len(sent) == n


def test_sync_stocks_from_file(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "s.db"))
    monkeypatch.setattr(config, "DART_API_KEY", "")
    db.init_db()
    db.add_stock("옛종목", ["옛종목"])
    db.add_stock("삼성전자", ["삼성전자"], "005930", "00126380")
    f = tmp_path / "stocks.json"
    f.write_text(json.dumps([{"name": "005930", "keywords": ["삼성전자", "삼전"]},
                             {"name": "새종목"}], ensure_ascii=False), encoding="utf-8")
    radar.sync_stocks(str(f))
    stocks = {s["name"]: s for s in db.list_stocks()}
    assert set(stocks) == {"삼성전자", "새종목"}            # 목록에 없는 종목은 삭제
    assert stocks["삼성전자"]["keywords"] == ["삼성전자", "삼전"]  # 종목코드로도 매칭, 키워드 갱신
    assert stocks["새종목"]["keywords"] == ["새종목"]


def test_errors_hide_secrets(monkeypatch):
    monkeypatch.setattr(config, "NAVER_CLIENT_SECRET", "SECRETVALUE123")
    msg = radar.hide_secrets("InvalidHeader: header value: 'SECRETVALUE123\n'")
    assert "SECRETVALUE123" not in msg and "***" in msg
