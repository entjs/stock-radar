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


# --- 재무 (분기 매출·영업이익) ---
FIN_URL = "https://opendart.fss.or.kr/api/fnlttSinglAcnt.json"
REPORTS = ["11013", "11012", "11014", "11011"]  # 1분기, 반기, 3분기, 사업보고서


def _amount(it, cumulative):
    raw = (it.get("thstrm_add_amount") if cumulative else None) or it.get("thstrm_amount") or ""
    raw = raw.replace(",", "").strip()
    try:
        return float(raw)
    except ValueError:
        return None


def pick_accounts(items, reprt):
    """연결(CFS) 우선, 없으면 별도(OFS). 반환값은 보고서 기준 누적 금액."""
    cumulative = reprt in ("11012", "11014")  # 반기·3분기는 누적칸(thstrm_add_amount)을 씀
    for fs in ("CFS", "OFS"):
        rows = [it for it in items if it.get("fs_div") == fs and it.get("sj_div") == "IS"]
        if not rows:
            continue
        out = {"revenue": None, "op_income": None, "net_income": None}
        for it in rows:
            nm = it.get("account_nm", "").replace(" ", "")
            if out["revenue"] is None and (nm.startswith("매출") or nm in ("수익(매출액)", "영업수익")):
                out["revenue"] = _amount(it, cumulative)
            elif out["op_income"] is None and nm.startswith("영업이익"):
                out["op_income"] = _amount(it, cumulative)
            elif out["net_income"] is None and nm.startswith("당기순이익"):
                out["net_income"] = _amount(it, cumulative)
        if out["revenue"] is not None or out["op_income"] is not None:
            return out
    return None


def fetch_financials(corp_code, year, reprt):
    """해당 보고서가 아직 없으면 None."""
    r = requests.get(FIN_URL, params={"crtfc_key": config.DART_API_KEY, "corp_code": corp_code,
                                      "bsns_year": str(year), "reprt_code": reprt}, timeout=20)
    r.raise_for_status()
    data = r.json()
    if data.get("status") == "013":
        return None
    if data.get("status") != "000":
        raise RuntimeError(f"DART 오류 {data.get('status')}: {data.get('message')}")
    return pick_accounts(data.get("list", []), reprt)


def to_quarters(rows):
    """누적 값(1분기/반기/3분기/연간)을 분기별 값으로 바꿉니다. rows: db.get_financials 결과."""
    by = {(r["year"], r["reprt"]): r for r in rows}
    out = []
    for year in sorted({r["year"] for r in rows}):
        prev = None
        for q, reprt in enumerate(REPORTS, start=1):
            cur = by.get((year, reprt))
            if not cur:
                break  # 앞 분기가 없으면 차이를 구할 수 없음
            item = {"period": f"{year} Q{q}", "year": year, "q": q}
            for k in ("revenue", "op_income", "net_income"):
                v, p = cur[k], (prev or {}).get(k) if prev else 0
                item[k] = None if v is None or p is None else v - (p or 0)
            out.append(item)
            prev = cur
    return out
