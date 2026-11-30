"""SQLite 저장소. MVP 단계에서는 파일 하나로 충분합니다."""
import json
import sqlite3
from contextlib import contextmanager

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS watchlist (
    id          INTEGER PRIMARY KEY,
    name        TEXT UNIQUE NOT NULL,
    stock_code  TEXT,
    corp_code   TEXT,
    keywords    TEXT NOT NULL,              -- 쉼표 구분
    created_at  TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS trend (
    stock_id INTEGER, date TEXT, ratio REAL,
    PRIMARY KEY (stock_id, date)
);
CREATE TABLE IF NOT EXISTS news (
    link TEXT PRIMARY KEY, stock_id INTEGER, title TEXT, description TEXT,
    pub_date TEXT, is_new_biz INTEGER DEFAULT 0,
    collected_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS disclosures (
    rcept_no TEXT PRIMARY KEY, stock_id INTEGER, report_nm TEXT, rcept_dt TEXT,
    is_new_biz INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS alerts (
    alert_key TEXT PRIMARY KEY, stock_id INTEGER, kind TEXT, message TEXT,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_news_stock_date ON news(stock_id, pub_date);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS price (
    stock_id INTEGER, date TEXT, close REAL, volume INTEGER,
    PRIMARY KEY (stock_id, date)
);
-- DART 단일회사 주요계정. 값은 보고서 기준 누적(1분기=3개월, 반기=6개월, 3분기=9개월, 사업=12개월)
CREATE TABLE IF NOT EXISTS financials (
    stock_id INTEGER, year INTEGER, reprt TEXT, revenue REAL, op_income REAL, net_income REAL,
    PRIMARY KEY (stock_id, year, reprt)
);
"""

CREATE_EXPORTS = """
CREATE TABLE IF NOT EXISTS exports (
    hs TEXT, ym TEXT, cnty TEXT, cnty_name TEXT, usd REAL, kg REAL,
    PRIMARY KEY (hs, ym, cnty)      -- cnty='ALL' 은 전체 합계, 나머지는 수출 상위 국가
);
"""

CREATE_YOUTUBE = """
CREATE TABLE IF NOT EXISTS youtube (
    stock_id INTEGER, date TEXT, videos INTEGER, views INTEGER, capped INTEGER DEFAULT 0,
    top TEXT DEFAULT '[]',                       -- 조회수 상위 영상 [{id,title,channel,views}]
    collected_at TEXT DEFAULT (datetime('now','localtime')),
    PRIMARY KEY (stock_id, date)
);
"""

MIGRATIONS = [  # 예전 DB 파일에 새 칸 추가
    "ALTER TABLE watchlist ADD COLUMN category TEXT DEFAULT ''",
    "ALTER TABLE watchlist ADD COLUMN position INTEGER DEFAULT 0",
    "ALTER TABLE watchlist ADD COLUMN exports TEXT DEFAULT '[]'",  # 연결된 수출 품목 [{hs, label}]
    "ALTER TABLE watchlist ADD COLUMN yt_keywords TEXT DEFAULT ''",  # 유튜브 검색어 (비우면 keywords 사용)
]


@contextmanager
def connect(path=None):
    conn = sqlite3.connect(path or config.DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db(path=None):
    with connect(path) as c:
        c.executescript(SCHEMA)
        c.executescript(CREATE_EXPORTS)
        c.executescript(CREATE_YOUTUBE)
        cols = {r["name"] for r in c.execute("PRAGMA table_info(watchlist)")}
        for sql in MIGRATIONS:
            if sql.split("ADD COLUMN ")[1].split()[0] not in cols:
                c.execute(sql)


# --- 관심 종목 ---
def add_stock(name, keywords, stock_code=None, corp_code=None, category="", position=0):
    with connect() as c:
        c.execute(
            "INSERT OR REPLACE INTO watchlist(name, stock_code, corp_code, keywords, category, position) "
            "VALUES (?,?,?,?,?,?)",
            (name, stock_code, corp_code, ",".join(keywords), category, position),
        )


def remove_stock(name):
    with connect() as c:
        row = c.execute("SELECT id FROM watchlist WHERE name=?", (name,)).fetchone()
        if not row:
            return False
        sid = row["id"]
        for t in ("trend", "news", "disclosures", "alerts", "price", "financials", "youtube"):
            c.execute(f"DELETE FROM {t} WHERE stock_id=?", (sid,))
        c.execute("DELETE FROM watchlist WHERE id=?", (sid,))
        return True


def update_stock(stock_id, **fields):
    """keywords / category / position / name 을 바꿉니다."""
    for k in ("keywords", "yt_keywords"):
        if k in fields:
            fields[k] = ",".join(fields[k])
    if "exports" in fields:
        fields["exports"] = json.dumps(fields["exports"], ensure_ascii=False)
    with connect() as c:
        for k, v in fields.items():
            c.execute(f"UPDATE watchlist SET {k}=? WHERE id=?", (v, stock_id))


def list_stocks():
    with connect() as c:
        rows = c.execute("SELECT * FROM watchlist ORDER BY position, name").fetchall()
    return [dict(r) | {"keywords": r["keywords"].split(","), "exports": json.loads(r["exports"] or "[]"),
                       "yt_keywords": [k for k in (r["yt_keywords"] or "").split(",") if k]}
            for r in rows]


# --- 검색량 ---
def replace_trend(stock_id, points):
    """데이터랩 값은 요청마다 최댓값=100으로 다시 정규화되므로 기간 전체를 덮어씁니다."""
    with connect() as c:
        c.execute("DELETE FROM trend WHERE stock_id=?", (stock_id,))
        c.executemany(
            "INSERT INTO trend(stock_id, date, ratio) VALUES (?,?,?)",
            [(stock_id, p["period"], p["ratio"]) for p in points],
        )


def get_trend(stock_id):
    with connect() as c:
        rows = c.execute(
            "SELECT date, ratio FROM trend WHERE stock_id=? ORDER BY date", (stock_id,)
        ).fetchall()
    return [dict(r) for r in rows]


# --- 뉴스 ---
def insert_news(stock_id, items):
    """새로 저장된 기사만 반환합니다."""
    new = []
    with connect() as c:
        for it in items:
            cur = c.execute(
                "INSERT OR IGNORE INTO news(link, stock_id, title, description, pub_date, is_new_biz) "
                "VALUES (?,?,?,?,?,?)",
                (it["link"], stock_id, it["title"], it["description"], it["pub_date"], int(it["is_new_biz"])),
            )
            if cur.rowcount:
                new.append(it)
    return new


def news_counts(stock_id, since_iso):
    with connect() as c:
        rows = c.execute(
            "SELECT pub_date FROM news WHERE stock_id=? AND pub_date>=?", (stock_id, since_iso)
        ).fetchall()
    return [r["pub_date"] for r in rows]


def news_between(stock_id, start_iso, end_iso, limit=20):
    """[start, end) 사이에 나온 기사 (급증 원인 찾기용). 신사업 기사를 먼저 보여 줍니다."""
    with connect() as c:
        rows = c.execute(
            "SELECT * FROM news WHERE stock_id=? AND pub_date>=? AND pub_date<? "
            "ORDER BY is_new_biz DESC, pub_date DESC LIMIT ?", (stock_id, start_iso, end_iso, limit)
        ).fetchall()
    return [dict(r) for r in rows]


def recent_news(stock_id, limit=50):
    with connect() as c:
        rows = c.execute(
            "SELECT * FROM news WHERE stock_id=? ORDER BY pub_date DESC LIMIT ?", (stock_id, limit)
        ).fetchall()
    return [dict(r) for r in rows]


# --- 공시 ---
def insert_disclosures(stock_id, items):
    new = []
    with connect() as c:
        for it in items:
            cur = c.execute(
                "INSERT OR IGNORE INTO disclosures(rcept_no, stock_id, report_nm, rcept_dt, is_new_biz) "
                "VALUES (?,?,?,?,?)",
                (it["rcept_no"], stock_id, it["report_nm"], it["rcept_dt"], int(it["is_new_biz"])),
            )
            if cur.rowcount:
                new.append(it)
    return new


def recent_disclosures(stock_id, limit=30):
    with connect() as c:
        rows = c.execute(
            "SELECT * FROM disclosures WHERE stock_id=? ORDER BY rcept_dt DESC, rcept_no DESC LIMIT ?",
            (stock_id, limit),
        ).fetchall()
    return [dict(r) for r in rows]


# --- 알림 (중복 방지) ---
def record_alert(alert_key, stock_id, kind, message):
    """처음 보는 알림이면 True. 같은 알림을 두 번 보내지 않게 합니다."""
    with connect() as c:
        cur = c.execute(
            "INSERT OR IGNORE INTO alerts(alert_key, stock_id, kind, message) VALUES (?,?,?,?)",
            (alert_key, stock_id, kind, message),
        )
        return cur.rowcount == 1


def recent_alerts(limit=50):
    with connect() as c:
        rows = c.execute(
            "SELECT a.*, w.name FROM alerts a LEFT JOIN watchlist w ON a.stock_id=w.id "
            "ORDER BY a.created_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


# --- 기타 (마지막 수집 시각 등) ---
def set_meta(key, value):
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?,?)", (key, value))


def get_meta(key):
    with connect() as c:
        row = c.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else None


# --- 주가 ---
def upsert_prices(stock_id, rows):
    with connect() as c:
        c.executemany("INSERT OR REPLACE INTO price(stock_id, date, close, volume) VALUES (?,?,?,?)",
                      [(stock_id, r["date"], r["close"], r["volume"]) for r in rows])


def get_prices(stock_id):
    with connect() as c:
        rows = c.execute("SELECT date, close, volume FROM price WHERE stock_id=? ORDER BY date",
                         (stock_id,)).fetchall()
    return [dict(r) for r in rows]


def last_price_date(stock_id):
    with connect() as c:
        row = c.execute("SELECT MAX(date) d FROM price WHERE stock_id=?", (stock_id,)).fetchone()
    return row["d"]


# --- 재무 (DART) ---
def upsert_financials(stock_id, year, reprt, revenue, op_income, net_income):
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO financials VALUES (?,?,?,?,?,?)",
                  (stock_id, year, reprt, revenue, op_income, net_income))


def get_financials(stock_id):
    with connect() as c:
        rows = c.execute("SELECT year, reprt, revenue, op_income, net_income FROM financials "
                         "WHERE stock_id=? ORDER BY year", (stock_id,)).fetchall()
    return [dict(r) for r in rows]


# --- 유튜브 ---
def save_youtube_day(stock_id, day, s):
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO youtube(stock_id, date, videos, views, capped, top) VALUES (?,?,?,?,?,?)",
                  (stock_id, day, s["videos"], s["views"], int(s["capped"]), json.dumps(s["top"], ensure_ascii=False)))


def youtube_dates(stock_id):
    with connect() as c:
        return {r["date"] for r in c.execute("SELECT date FROM youtube WHERE stock_id=?", (stock_id,))}


def get_youtube(stock_id):
    with connect() as c:
        rows = c.execute("SELECT date, videos, views, capped, top FROM youtube WHERE stock_id=? ORDER BY date",
                         (stock_id,)).fetchall()
    return [dict(r) | {"top": json.loads(r["top"] or "[]")} for r in rows]


def clear_youtube(stock_id):
    """검색어를 바꾸면 예전 숫자와 섞이지 않게 비웁니다."""
    with connect() as c:
        c.execute("DELETE FROM youtube WHERE stock_id=?", (stock_id,))


# --- 수출 (관세청) ---
def save_export_month(hs, ym, data):
    with connect() as c:
        c.execute("DELETE FROM exports WHERE hs=? AND ym=?", (hs, ym))
        rows = [(hs, ym, "ALL", "전체", data["total"]["usd"], data["total"]["kg"])]
        rows += [(hs, ym, x["cnty"], x["name"], x["usd"], x["kg"]) for x in data["countries"]]
        c.executemany("INSERT INTO exports VALUES (?,?,?,?,?,?)", rows)


def export_months(hs):
    with connect() as c:
        return {r["ym"] for r in c.execute("SELECT DISTINCT ym FROM exports WHERE hs=?", (hs,))}


def get_exports(hs):
    """월별 전체 수출 [{'ym','usd','kg'}]"""
    with connect() as c:
        rows = c.execute("SELECT ym, usd, kg FROM exports WHERE hs=? AND cnty='ALL' ORDER BY ym", (hs,)).fetchall()
    return [dict(r) for r in rows]


def get_export_countries(hs, ym):
    with connect() as c:
        rows = c.execute("SELECT cnty, cnty_name, usd FROM exports WHERE hs=? AND ym=? AND cnty!='ALL' "
                         "ORDER BY usd DESC", (hs, ym)).fetchall()
    return [dict(r) for r in rows]
