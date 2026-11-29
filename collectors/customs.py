"""관세청 품목별 국가별 수출입실적 (공공데이터포털). 월 단위, 매월 15일경 전월 자료 반영.

https://www.data.go.kr/data/15100475/openapi.do
"""
import time
import xml.etree.ElementTree as ET
from collections import defaultdict

import requests

import config

URL = "https://apis.data.go.kr/1220000/nitemtrade/getNitemtradeList"


def parse(xml_bytes, top=10):
    """한 달 응답 -> {'total': {...}, 'countries': [...]} (수출 상위 top 개국). 자료가 없으면 None."""
    root = ET.fromstring(xml_bytes)
    code = root.findtext(".//resultCode")
    if code not in (None, "00"):
        raise RuntimeError(f"관세청 API 오류 {code}: {root.findtext('.//resultMsg')}")
    total, by_cnty = None, defaultdict(lambda: {"usd": 0.0, "kg": 0.0, "name": ""})
    for it in root.findall(".//item"):
        usd, kg = float(it.findtext("expDlr") or 0), float(it.findtext("expWgt") or 0)
        if it.findtext("year") == "총계":
            total = {"usd": usd, "kg": kg}
            continue
        c = by_cnty[it.findtext("statCd") or "-"]
        c["usd"] += usd
        c["kg"] += kg
        c["name"] = it.findtext("statCdCntnKor1") or ""
    if total is None or total["usd"] <= 0:
        return None
    countries = sorted(({"cnty": k, **v} for k, v in by_cnty.items()), key=lambda x: -x["usd"])[:top]
    return {"total": total, "countries": countries}


def fetch_month(hs, ym, tries=3):
    """hs: HS 코드(2~10자리), ym: 'YYYYMM'. 공공데이터포털은 해외(GitHub 서버)에서 느릴 때가 있어 재시도합니다."""
    for attempt in range(tries):
        try:
            r = requests.get(URL, params={"serviceKey": config.DATA_GO_KR_KEY, "strtYymm": ym, "endYymm": ym,
                                          "hsSgn": hs}, timeout=(10, 40))
            r.raise_for_status()
            return parse(r.content)
        except (requests.Timeout, requests.ConnectionError):
            if attempt == tries - 1:
                raise
            time.sleep(3 * (attempt + 1))
