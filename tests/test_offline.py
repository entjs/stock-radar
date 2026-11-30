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
    db.insert_disclosures(1, [{"rcept_no": "20260101000001", "report_nm": "예전 공시", "rcept_dt": "20260101",
                               "is_new_biz": False}])  # 이미 공시를 받아 본 종목 (첫 수집 아님)

    monkeypatch.setattr(naver_trend, "fetch_trend",
                        lambda n, k: series([20, 22, 19, 21, 20, 23, 18] * 4 + [90]))
    now = datetime.now()
    fake_news = [{"link": f"https://ex.com/{i}", "title": "테스트전자 로봇 신사업 진출" if i == 0 else "기사",
                  "description": "", "pub_date": (now - timedelta(minutes=i)).strftime("%Y-%m-%d %H:%M:%S"),
                  "is_new_biz": i == 0} for i in range(15)]
    monkeypatch.setattr(naver_news, "fetch_news", lambda q, pages=1: fake_news)
    monkeypatch.setattr(dart, "fetch_disclosures", lambda c, days=None: [
        {"rcept_no": "20261130000001", "report_nm": "단일판매ㆍ공급계약체결", "rcept_dt": "20261130", "is_new_biz": True}])
    monkeypatch.setattr(radar.price, "fetch_prices", lambda code, since=None: [
        {"date": "2026-11-27", "close": 1000.0, "volume": 10}, {"date": "2026-11-30", "close": 1100.0, "volume": 20}])
    monkeypatch.setattr(dart, "fetch_financials", lambda c, y, r: (
        {"revenue": 100.0, "op_income": 10.0, "net_income": 5.0} if (y, r) == (2026, "11013") else None))
    monkeypatch.setattr(radar.time, "sleep", lambda s: None)

    sent = []
    monkeypatch.setattr(radar.notifier, "send", sent.append)
    radar.run_once()
    kinds = {a["kind"] for a in db.recent_alerts()}
    assert kinds == {"trend", "news_spike", "new_biz_news", "dart"}
    n = len(sent)
    radar.run_once()          # 두 번 돌려도 같은 알림은 다시 안 보냄
    assert len(sent) == n
    assert len(db.get_prices(1)) == 2
    assert db.get_financials(1)[0]["revenue"] == 100.0
    assert db.get_meta("last_errors") == ""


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


def test_price_parse():
    from collectors import price
    text = """ [['날짜', '시가', '고가', '저가', '종가', '거래량', '외국인소진율'],
    ["20261126", 1296000, 1324000, 1280000, 1316000, 41990, 18.27],
    ["20261127", 1326000, 1330000, 1272000, 1302000, 33555, 18.27]
    ]"""
    rows = price.parse(text)
    assert rows[1] == {"date": "2026-11-27", "close": 1302000.0, "volume": 33555}


def test_quarters_from_cumulative():
    rows = [{"year": 2025, "reprt": r, "revenue": v, "op_income": None, "net_income": None}
            for r, v in [("11013", 529), ("11012", 1082), ("11014", 1714), ("11011", 2351)]]
    q = dart.to_quarters(rows)
    assert [x["revenue"] for x in q] == [529, 553, 632, 637]
    assert q[3]["period"] == "2025 Q4"


def test_pick_accounts_uses_cumulative_for_half_year():
    items = [{"fs_div": "CFS", "sj_div": "IS", "account_nm": "매출액",
              "thstrm_amount": "553", "thstrm_add_amount": "1,082"},
             {"fs_div": "CFS", "sj_div": "IS", "account_nm": "영업이익",
              "thstrm_amount": "120", "thstrm_add_amount": "254"}]
    assert dart.pick_accounts(items, "11012") == {"revenue": 1082.0, "op_income": 254.0, "net_income": None}


def test_spike_events_and_returns():
    import analysis
    tr = [{"date": p["period"], "ratio": p["ratio"]}
          for p in series([20, 22, 19, 21, 20, 23, 18] * 4 + [80, 30, 20, 21])]
    ev = analysis.spike_events(tr)
    assert len(ev) == 1 and ev[0]["date"] == tr[28]["date"]
    prices = [{"date": p["date"], "close": 100 + i} for i, p in enumerate(tr)]
    r = analysis.event_returns(prices, ev, horizons=(1, 3))
    assert r[0]["r1"] == round((128 / 127 - 1) * 100, 1)


def test_sync_categories_and_codes(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "c.db"))
    monkeypatch.setattr(config, "DART_API_KEY", "")
    db.init_db()
    f = tmp_path / "stocks.json"
    f.write_text(json.dumps([
        {"category": "식품", "name": "삼양식품", "code": "003230", "keywords": ["불닭"]},
        {"category": "엔터", "name": "JYP", "code": "035900"}], ensure_ascii=False), encoding="utf-8")
    radar.sync_stocks(str(f))
    s = db.list_stocks()
    assert [(x["name"], x["category"], x["stock_code"]) for x in s] == [("삼양식품", "식품", "003230"), ("JYP", "엔터", "035900")]


def test_customs_parse_total_and_top_countries():
    from collectors import customs
    xml = """<?xml version="1.0" encoding="UTF-8"?><response><header><resultCode>00</resultCode></header><body><items>
    <item><expDlr>300</expDlr><expWgt>30</expWgt><statCd>-</statCd><year>총계</year></item>
    <item><expDlr>100</expDlr><expWgt>10</expWgt><statCd>US</statCd><statCdCntnKor1>미국</statCdCntnKor1><year>2025.10</year></item>
    <item><expDlr>50</expDlr><expWgt>5</expWgt><statCd>US</statCd><statCdCntnKor1>미국</statCdCntnKor1><year>2025.10</year></item>
    <item><expDlr>150</expDlr><expWgt>15</expWgt><statCd>CN</statCd><statCdCntnKor1>중국</statCdCntnKor1><year>2025.10</year></item>
    </items></body></response>""".encode("utf-8")
    d = customs.parse(xml)
    assert d["total"]["usd"] == 300
    assert [(c["cnty"], c["usd"]) for c in d["countries"]] == [("US", 150), ("CN", 150)] or \
           [(c["cnty"], c["usd"]) for c in d["countries"]] == [("CN", 150), ("US", 150)]
    assert customs.parse(b"<response><header><resultCode>00</resultCode></header><body><items/></body></response>") is None


def test_export_months_wanted(monkeypatch):
    monkeypatch.setattr(config, "EXPORT_MONTHS", 3)
    assert radar.export_months_wanted(date(2026, 2, 10)) == ["202511", "202512", "202601"]


def test_hide_secrets_url_encoded(monkeypatch):
    monkeypatch.setattr(config, "DATA_GO_KR_KEY", "ab+cd/ef==")
    msg = radar.hide_secrets("HTTPError for url: https://x?serviceKey=ab%2Bcd%2Fef%3D%3D&hsSgn=1")
    assert "ab%2Bcd" not in msg and "***" in msg


def test_export_yoy_and_monthly_traffic():
    import analysis
    rows = [{"ym": "202410", "usd": 100.0}, {"ym": "202510", "usd": 150.0}]
    assert analysis.export_yoy(rows)[1]["yoy"] == 50.0
    mt = analysis.monthly_traffic([{"date": "2025-10-01", "ratio": 10}, {"date": "2025-10-02", "ratio": 30}])
    assert mt == {"202510": 20.0}


def test_exports_missing_triggers_retry(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "e.db"))
    monkeypatch.setattr(config, "DATA_GO_KR_KEY", "k")
    monkeypatch.setattr(config, "EXPORT_MONTHS", 3)
    db.init_db()
    db.add_stock("라면회사", ["라면"])
    db.update_stock(1, exports=[{"hs": "1902301010", "label": "라면"}])
    assert radar.exports_missing()
    months = radar.export_months_wanted()
    for ym in months[:-1]:   # 지난달은 발표 전일 수 있어 없어도 됨
        db.save_export_month("1902301010", ym, {"total": {"usd": 1, "kg": 1}, "countries": []})
    assert not radar.exports_missing()


def test_youtube_query_and_day_range():
    from collectors import youtube
    assert youtube.build_query(["불닭볶음면", "buldak noodle", " "]) == '불닭볶음면|"buldak noodle"'
    # 한국 시간 11/20 하루 = UTC 11/19 15:00 ~ 11/20 15:00
    assert youtube.day_range(date(2026, 11, 20)) == ("2026-11-19T15:00:00Z", "2026-11-20T15:00:00Z")
    s = youtube.summarize([{"id": "a", "title": "", "channel": "", "views": 5},
                           {"id": "b", "title": "", "channel": "", "views": 50}], capped=False)
    assert (s["videos"], s["views"], s["top"][0]["id"]) == (2, 55, "b")


def test_job_youtube_fills_missing_days_within_budget(tmp_path, monkeypatch):
    from collectors import youtube
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "y.db"))
    monkeypatch.setattr(config, "YOUTUBE_API_KEY", "k")
    monkeypatch.setattr(config, "YOUTUBE_BACKFILL_DAYS", 3)
    monkeypatch.setattr(config, "YOUTUBE_DAILY_SEARCHES", 8)   # 종목 2개 × 3일 = 6회 필요, 1회당 최대 2검색으로 계산
    db.init_db()
    db.add_stock("A", ["a"])
    db.add_stock("B", ["b"])
    calls = []

    def fake_fetch(keywords, day):
        calls.append((keywords[0], day))
        return {"videos": 3, "views": 30, "capped": False, "top": []}, 1
    monkeypatch.setattr(youtube, "fetch_day", fake_fetch)

    radar.job_youtube()
    assert len(calls) == 6                        # 상한(8)이 MAX_PAGES 여유를 남겨도 6회는 다 들어감
    assert not radar.youtube_missing()
    radar.job_youtube()
    assert len(calls) == 6                        # 다 받았으면 다시 부르지 않음
    assert db.get_youtube(1)[-1]["videos"] == 3


def test_youtube_cleared_when_keywords_change(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "k.db"))
    monkeypatch.setattr(config, "DART_API_KEY", "")
    db.init_db()
    f = tmp_path / "stocks.json"
    f.write_text(json.dumps([{"name": "A", "keywords": ["a"]}]), encoding="utf-8")
    radar.sync_stocks(str(f))
    db.save_youtube_day(1, "2026-11-20", {"videos": 1, "views": 1, "capped": False, "top": []})
    radar.sync_stocks(str(f))
    assert db.get_youtube(1)                      # 그대로면 유지
    f.write_text(json.dumps([{"name": "A", "keywords": ["a"], "yt_keywords": ["buldak"]}]), encoding="utf-8")
    radar.sync_stocks(str(f))
    assert not db.get_youtube(1)                  # 검색어가 바뀌면 비움
    assert db.list_stocks()[0]["yt_keywords"] == ["buldak"]


def test_news_between(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "n.db"))
    db.init_db()
    db.add_stock("A", ["a"])
    db.insert_news(1, [{"link": "l1", "title": "일반", "description": "", "pub_date": "2026-11-20 10:00:00", "is_new_biz": False},
                       {"link": "l2", "title": "수주", "description": "", "pub_date": "2026-11-20 09:00:00", "is_new_biz": True},
                       {"link": "l3", "title": "범위 밖", "description": "", "pub_date": "2026-11-22 09:00:00", "is_new_biz": False}])
    got = db.news_between(1, "2026-11-19", "2026-11-21")
    assert [n["link"] for n in got] == ["l2", "l1"]   # 신사업 기사 먼저, 범위 밖 제외
