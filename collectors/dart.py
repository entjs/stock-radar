"""DART(금융감독원 전자공시) OpenAPI. 하루 20,000회 한도."""
import io
import json
import os
import zipfile
import xml.etree.ElementTree as ET
from datetime import date, timedelta

import requests

import config

LIST_URL = "https://opendart.fss.or.kr/api/list.json"
CORP_URL = "https://opendart.fss.or.kr/api/corpCode.xml"
CORP_CACHE = "corp_codes.json"
VIEW_URL = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo={}"


def load_corp_codes(refresh=False):
    """상장사 고유번호 목록(종목코드 -> corp_code)을 받아 파일로 캐시합니다."""
    if os.path.exists(CORP_CACHE) and not refresh:
        with open(CORP_CACHE, encoding="utf-8") as f:
            return json.load(f)
    r = requests.get(CORP_URL, params={"crtfc_key": config.DART_API_KEY}, timeout=60)
    r.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        root = ET.fromstring(z.read(z.namelist()[0]))
    corps = []
    for el in root.iter("list"):
        stock_code = (el.findtext("stock_code") or "").strip()
        if stock_code:  # 상장사만
            corps.append({
                "corp_code": el.findtext("corp_code"),
                "corp_name": el.findtext("corp_name"),
                "stock_code": stock_code,
            })
    with open(CORP_CACHE, "w", encoding="utf-8") as f:
        json.dump(corps, f, ensure_ascii=False)
    return corps


def find_corp(name_or_code):
    corps = load_corp_codes()
    for c in corps:
        if name_or_code in (c["stock_code"], c["corp_name"]):
            return c
    return None


def is_new_business(report_nm):
    return any(k in report_nm for k in config.NEW_BIZ_DART_KEYWORDS)


def fetch_disclosures(corp_code, days=None):
    days = days or config.DART_LOOKBACK_DAYS
    params = {
        "crtfc_key": config.DART_API_KEY,
        "corp_code": corp_code,
        "bgn_de": (date.today() - timedelta(days=days)).strftime("%Y%m%d"),
        "end_de": date.today().strftime("%Y%m%d"),
        "page_count": 100,
    }
    r = requests.get(LIST_URL, params=params, timeout=15)
    r.raise_for_status()
    data = r.json()
    if data.get("status") == "013":  # 조회된 데이터 없음
        return []
    if data.get("status") != "000":
        raise RuntimeError(f"DART 오류 {data.get('status')}: {data.get('message')}")
    return [
        {
            "rcept_no": it["rcept_no"],
            "report_nm": it["report_nm"].strip(),
            "rcept_dt": it["rcept_dt"],
            "is_new_biz": is_new_business(it["report_nm"]),
        }
        for it in data.get("list", [])
    ]
