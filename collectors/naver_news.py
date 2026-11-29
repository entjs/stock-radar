"""네이버 뉴스 검색 API (NAVER API HUB). 하루 25,000회 한도라 30분마다 돌려도 여유롭습니다."""
import html
import re
from email.utils import parsedate_to_datetime

import requests

import config

URL = f"{config.NAVER_API_BASE}/search/v1/news"
TAG = re.compile(r"<[^>]+>")


def clean(text):
    return html.unescape(TAG.sub("", text or "")).strip()


def is_new_business(text, keywords=None):
    keywords = keywords or config.NEW_BIZ_NEWS_KEYWORDS
    return any(k.lower() in text.lower() for k in keywords)


def parse_items(items):
    out = []
    for it in items:
        title, desc = clean(it.get("title")), clean(it.get("description"))
        try:
            pub = parsedate_to_datetime(it["pubDate"]).strftime("%Y-%m-%d %H:%M:%S")
        except (KeyError, TypeError, ValueError):
            continue
        out.append({
            "link": it.get("originallink") or it.get("link"),
            "title": title,
            "description": desc,
            "pub_date": pub,  # 한국 시간(+0900) 그대로
            "is_new_biz": is_new_business(f"{title} {desc}"),
        })
    return out


def fetch_news(query, pages=1):
    """최신순으로 100건씩 pages 만큼 가져옵니다 (최대 10페이지)."""
    headers = config.naver_headers()
    out = []
    for p in range(min(pages, 10)):
        params = {"query": query, "display": 100, "start": 1 + p * 100, "sort": "date"}
        r = requests.get(URL, params=params, headers=headers, timeout=15)
        config.raise_for_naver(r)
        items = r.json().get("items", [])
        out.extend(parse_items(items))
        if len(items) < 100:
            break
    return out
