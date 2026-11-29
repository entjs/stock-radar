"""급증 탐지. 외부 호출이 없는 순수 함수라 테스트하기 쉽습니다."""
import statistics
from collections import Counter
from datetime import datetime, timedelta

import config


def detect_trend_spike(series, baseline_days=None, z_th=None, min_change=None, min_level=None):
    """series: 날짜순 [{'date'|'period', 'ratio'}]. 마지막 날이 기준 기간 대비 튀었는지 판단."""
    baseline_days = baseline_days or config.TREND_BASELINE_DAYS
    z_th = config.TREND_Z_THRESHOLD if z_th is None else z_th
    min_change = config.TREND_MIN_CHANGE if min_change is None else min_change
    min_level = config.TREND_MIN_LEVEL if min_level is None else min_level

    if len(series) < baseline_days + 1:
        return None
    values = [p["ratio"] for p in series]
    hist, latest = values[-(baseline_days + 1):-1], values[-1]
    mean, sd = statistics.mean(hist), statistics.pstdev(hist)

    if latest < min_level:
        return None
    change = (latest - mean) / mean if mean > 0 else float("inf")
    z = (latest - mean) / sd if sd > 0 else float("inf")
    if z >= z_th and change >= min_change:
        last = series[-1]
        return {
            "date": last.get("date") or last.get("period"),
            "latest": latest, "mean": round(mean, 1),
            "change_pct": round(change * 100) if change != float("inf") else None,
            "z": round(z, 1) if z != float("inf") else None,
        }
    return None


def detect_news_spike(pub_dates, now=None, baseline_days=None, multiplier=None, min_count=None):
    """pub_dates: 'YYYY-MM-DD HH:MM:SS' 목록. 최근 24시간 기사 수 vs 그 전 N일 일평균."""
    now = now or datetime.now()
    baseline_days = baseline_days or config.NEWS_BASELINE_DAYS
    multiplier = multiplier or config.NEWS_SPIKE_MULTIPLIER
    min_count = config.NEWS_SPIKE_MIN_COUNT if min_count is None else min_count

    cut_recent = now - timedelta(hours=24)
    cut_base = cut_recent - timedelta(days=baseline_days)
    recent = base = 0
    for s in pub_dates:
        t = datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
        if t >= cut_recent:
            recent += 1
        elif t >= cut_base:
            base += 1
    daily_avg = base / baseline_days
    if recent >= min_count and recent >= multiplier * max(daily_avg, 1):
        return {"recent_24h": recent, "daily_avg": round(daily_avg, 1),
                "ratio": round(recent / max(daily_avg, 1), 1)}
    return None


def daily_counts(pub_dates):
    return dict(sorted(Counter(s[:10] for s in pub_dates).items()))
