"""일별 주가 (네이버 증권 차트 데이터, 키 필요 없음).

공식 API가 아니라서 형식이 바뀌면 실패할 수 있습니다. 실패해도 다른 수집은 계속됩니다.
"""
import ast
from datetime import date, timedelta

import requests

URL = "https://fchart.stock.naver.com/siseJson.naver"


def parse(text):
    """[['날짜','시가','고가','저가','종가','거래량',...], ["20261120", 1, 2, 3, 4, 5, 6.0], ...] 형태."""
    rows = ast.literal_eval(text.strip())
    out = []
    for r in rows[1:]:
        d = str(r[0]).strip()
        if len(d) != 8:
            continue
        out.append({"date": f"{d[:4]}-{d[4:6]}-{d[6:]}", "close": float(r[4]), "volume": int(r[5])})
    return out


def fetch_prices(stock_code, since=None, days=1100):
    start = since or (date.today() - timedelta(days=days))
    params = {"symbol": stock_code, "requestType": 1, "timeframe": "day",
              "startTime": start.strftime("%Y%m%d"), "endTime": date.today().strftime("%Y%m%d")}
    r = requests.get(URL, params=params, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    return parse(r.text)
