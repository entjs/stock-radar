"""네이버 데이터랩 검색어 트렌드 API (NAVER API HUB).

- 일 단위 데이터이고 보통 하루 정도 늦게 반영됩니다(실시간 아님).
- 값(ratio)은 요청 안에서 최댓값을 100으로 둔 상대값입니다.
  여러 종목을 한 요청에 묶으면 큰 종목에 작은 종목이 눌리므로 종목당 1요청으로 보냅니다.
- 하루 호출 한도는 NAVER API HUB 콘솔에서 확인하세요.
"""
from datetime import date, timedelta

import requests

import config

URL = f"{config.NAVER_API_BASE}/search-trend/v1/search"


def fetch_trend(group_name, keywords, days=None):
    days = days or config.TREND_LOOKBACK_DAYS
    end = date.today()
    start = end - timedelta(days=days)
    body = {
        "startDate": start.isoformat(),
        "endDate": end.isoformat(),
        "timeUnit": "date",
        "keywordGroups": [{"groupName": group_name, "keywords": keywords[:20]}],
    }
    headers = config.naver_headers(json_body=True)
    r = requests.post(URL, json=body, headers=headers, timeout=15)
    config.raise_for_naver(r)
    results = r.json().get("results", [])
    return fill_missing_days(results[0]["data"] if results else [], start, end)


def fill_missing_days(points, start, end):
    """검색이 거의 없는 날은 응답에서 빠지므로 0으로 채워 날짜를 연속으로 만듭니다."""
    by_day = {p["period"]: p["ratio"] for p in points}
    if not by_day:
        return []
    last = max(by_day)  # 아직 집계 안 된 오늘 같은 꼬리는 채우지 않음
    out, d = [], start
    while d.isoformat() <= last and d <= end:
        k = d.isoformat()
        out.append({"period": k, "ratio": float(by_day.get(k, 0.0))})
        d += timedelta(days=1)
    return out
