"""유튜브 Data API v3 — 키워드별 하루 업로드 영상 수와 조회수.

틱톡·인스타 공식 데이터를 쓰기 어려워서 대신 보는 'SNS 화제성' 지표입니다(쇼츠 포함).

- 하루치(한국 시간 0시~24시)에 올라온 영상을 키워드로 검색합니다. 키워드는 '|'(OR)로 묶어 한 번에 찾습니다.
- 할당량: 하루 10,000 단위. 검색 1회 = 100 단위, 조회수 조회(videos.list) 50개당 1 단위.
  그래서 '하루에 한 번, 지난 하루치'만 받고, 검색은 하루 YOUTUBE_DAILY_SEARCHES 회까지만 씁니다.
- 조회수는 '수집한 시점'의 값이라 나중에 더 늘어납니다. 날짜끼리 비교할 때는 영상 수가 더 공정합니다.
"""
from datetime import date, datetime, timedelta, timezone

import requests

import config

SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"
VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"
KST = timezone(timedelta(hours=9))
MAX_PAGES = 2  # 하루 최대 100개까지 셉니다 (그 이상이면 '100+'로 표시)


def build_query(keywords):
    """['불닭볶음면', 'buldak'] → '"불닭볶음면"|"buldak"' (띄어쓰기 있는 키워드도 한 덩어리로)."""
    kws = [k.strip() for k in keywords if k and k.strip()]
    return "|".join(f'"{k}"' if " " in k else k for k in kws)


def day_range(day):
    """한국 시간 하루를 유튜브가 받는 UTC 시각 문자열 두 개로."""
    start = datetime(day.year, day.month, day.day, tzinfo=KST)
    end = start + timedelta(days=1)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    return start.astimezone(timezone.utc).strftime(fmt), end.astimezone(timezone.utc).strftime(fmt)


def _get(url, params):
    r = requests.get(url, params=params | {"key": config.YOUTUBE_API_KEY}, timeout=20)
    if not r.ok:
        try:
            reason = r.json()["error"]["errors"][0].get("reason", "")
        except Exception:
            reason = ""
        # quotaExceeded = 오늘 할당량 소진, keyInvalid = 키 오류. 키가 섞인 URL 은 보여 주지 않습니다.
        raise RuntimeError(f"YouTube API 오류 {r.status_code} {reason}".strip())
    return r.json()


def summarize(videos, capped):
    """videos: [{'id','title','channel','views'}] → 하루 요약."""
    top = sorted(videos, key=lambda v: v["views"], reverse=True)[:5]
    return {"videos": len(videos), "views": sum(v["views"] for v in videos), "capped": capped, "top": top}


def fetch_day(keywords, day):
    """하루치 요약과 이번에 쓴 검색 횟수를 돌려줍니다."""
    after, before = day_range(day)
    params = {"part": "id", "type": "video", "q": build_query(keywords), "maxResults": 50,
              "publishedAfter": after, "publishedBefore": before, "order": "date"}
    ids, token, searches = [], None, 0
    for _ in range(MAX_PAGES):
        data = _get(SEARCH_URL, params | ({"pageToken": token} if token else {}))
        searches += 1
        ids += [it["id"]["videoId"] for it in data.get("items", []) if it.get("id", {}).get("videoId")]
        token = data.get("nextPageToken")
        if not token:
            break
    ids = list(dict.fromkeys(ids))  # 중복 제거, 순서 유지
    videos = []
    for i in range(0, len(ids), 50):
        data = _get(VIDEOS_URL, {"part": "snippet,statistics", "id": ",".join(ids[i:i + 50])})
        for it in data.get("items", []):
            videos.append({"id": it["id"], "title": it["snippet"].get("title", ""),
                           "channel": it["snippet"].get("channelTitle", ""),
                           "views": int(it.get("statistics", {}).get("viewCount", 0) or 0)})
    return summarize(videos, capped=bool(token)), searches


def days_wanted(today=None, backfill=None):
    """받아야 할 날짜 (어제부터 거꾸로 backfill 일). 오늘은 아직 안 끝났으니 제외."""
    today = today or datetime.now(KST).date()
    backfill = backfill or config.YOUTUBE_BACKFILL_DAYS
    return [today - timedelta(days=i) for i in range(1, backfill + 1)]
