"""트래픽(검색량)이 주가·매출에 어떻게 반영되는지 보는 분석 함수들. 외부 호출 없음."""
import statistics

import pandas as pd


def spike_events(trend, baseline=28, z_th=2.5, min_change=0.5, min_level=15, gap=10):
    """검색량이 직전 baseline일 대비 튄 날짜들. 가까이 붙은 급증(gap일 이내)은 첫날만 셉니다.
    trend: [{'date', 'ratio'}] 날짜순"""
    events, last = [], None
    vals = [p["ratio"] for p in trend]
    for i in range(baseline, len(trend)):
        hist, v = vals[i - baseline:i], vals[i]
        mean, sd = statistics.mean(hist), statistics.pstdev(hist)
        if v < min_level or mean <= 0:
            continue
        z = (v - mean) / sd if sd > 0 else float("inf")
        change = (v - mean) / mean
        if z >= z_th and change >= min_change:
            d = pd.Timestamp(trend[i]["date"])
            if last is None or (d - last).days > gap:
                events.append({"date": trend[i]["date"], "ratio": v, "mean": round(mean, 1),
                               "change_pct": round(change * 100)})
                last = d
    return events


def _price_series(prices):
    s = pd.Series({pd.Timestamp(p["date"]): p["close"] for p in prices}).sort_index()
    return s[s > 0]


def event_returns(prices, events, horizons=(1, 5, 20)):
    """급증일 전날 종가 대비 h 거래일 뒤 수익률(%)."""
    s = _price_series(prices)
    out = []
    for e in events:
        d = pd.Timestamp(e["date"])
        before = s[s.index < d]
        after = s[s.index >= d]
        if before.empty or after.empty:
            continue
        base = before.iloc[-1]
        row = dict(e)
        for h in horizons:
            row[f"r{h}"] = round((after.iloc[h - 1] / base - 1) * 100, 1) if len(after) >= h else None
        out.append(row)
    return out


def normal_returns(prices, horizons=(1, 5, 20)):
    """아무 날이나 샀을 때의 평균 h 거래일 수익률(%) — 급증 후 수익률과 비교하는 기준."""
    s = _price_series(prices)
    out = {}
    for h in horizons:
        r = (s.shift(-h) / s - 1).dropna()
        out[f"r{h}"] = round(r.mean() * 100, 1) if len(r) else None
    return out


def summarize(rows, horizons=(1, 5, 20)):
    out = {"n": len(rows)}
    for h in horizons:
        vals = [r[f"r{h}"] for r in rows if r.get(f"r{h}") is not None]
        out[f"r{h}"] = round(statistics.mean(vals), 1) if vals else None
        out[f"win{h}"] = round(sum(v > 0 for v in vals) / len(vals) * 100) if vals else None
    return out


def lead_lag(trend, prices, max_lag=4):
    """주간 검색량 변화율과 lag 주 뒤 주가 수익률의 상관계수. lag>0 이면 '검색량이 먼저 움직임'."""
    if not trend or not prices:
        return []
    t = pd.Series({pd.Timestamp(p["date"]): p["ratio"] for p in trend}).resample("W").mean()
    s = _price_series(prices).resample("W").last()
    df = pd.DataFrame({"traffic": t.pct_change(fill_method=None), "ret": s.pct_change(fill_method=None)})
    df = df.replace([float("inf"), float("-inf")], pd.NA).dropna()
    out = []
    for lag in range(0, max_lag + 1):
        pair = pd.DataFrame({"x": df["traffic"], "y": df["ret"].shift(-lag)}).dropna()
        corr = pair["x"].corr(pair["y"]) if len(pair) >= 12 else None
        out.append({"lag": lag, "corr": None if corr is None or pd.isna(corr) else round(float(corr), 2),
                    "n": len(pair)})
    return out


def quarterly_traffic(trend):
    """분기별 평균 검색량. {'2026 Q1': 42.3, ...}"""
    if not trend:
        return {}
    s = pd.Series({pd.Timestamp(p["date"]): p["ratio"] for p in trend})
    q = s.groupby(s.index.to_period("Q")).mean()
    return {f"{p.year} Q{p.quarter}": round(float(v), 1) for p, v in q.items()}


def yoy(quarters, key="revenue"):
    """분기 값에 전년 동기 대비 증가율(%)을 붙입니다."""
    by = {(q["year"], q["q"]): q for q in quarters}
    out = []
    for q in quarters:
        prev = by.get((q["year"] - 1, q["q"]))
        g = None
        if prev and prev.get(key) and q.get(key) is not None and prev[key] > 0:
            g = round((q[key] / prev[key] - 1) * 100, 1)
        out.append(dict(q, **{f"{key}_yoy": g}))
    return out


def monthly_traffic(trend):
    """월별 평균 검색량. {'202510': 42.3, ...}"""
    if not trend:
        return {}
    s = pd.Series({pd.Timestamp(p["date"]): p["ratio"] for p in trend})
    m = s.groupby(s.index.to_period("M")).mean()
    return {f"{p.year}{p.month:02d}": round(float(v), 1) for p, v in m.items()}


def export_yoy(rows):
    """월별 수출 [{'ym','usd'}] 에 전년 동월 대비 증가율(%)을 붙입니다."""
    by = {r["ym"]: r["usd"] for r in rows}
    out = []
    for r in rows:
        prev = by.get(f"{int(r['ym'][:4]) - 1}{r['ym'][4:]}")
        out.append(dict(r, yoy=round((r["usd"] / prev - 1) * 100, 1) if prev else None))
    return out


def traffic_export_corr(trend, exports, lag=0):
    """월 평균 검색량과 lag 달 뒤 수출액의 상관계수 (월별 변화율 기준)."""
    t = monthly_traffic(trend)
    e = {r["ym"]: r["usd"] for r in exports}
    months = sorted(set(t) & set(e))
    if len(months) < 12:
        return None
    df = pd.DataFrame({"t": [t[m] for m in months], "e": [e[m] for m in months]}, index=months)
    df = df.pct_change(fill_method=None).replace([float("inf"), float("-inf")], pd.NA)
    pair = pd.DataFrame({"x": df["t"], "y": df["e"].shift(-lag)}).dropna()
    if len(pair) < 10:
        return None
    c = pair["x"].astype(float).corr(pair["y"].astype(float))
    return None if pd.isna(c) else round(float(c), 2)
