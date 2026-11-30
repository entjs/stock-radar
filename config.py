"""환경 변수와 탐지 기준값. 기준값은 .env 에서 덮어쓸 수 있습니다."""
import os
from dotenv import load_dotenv

load_dotenv()

# --- API 키 ---
NAVER_CLIENT_ID = os.getenv("NAVER_CLIENT_ID", "").strip()   # 복사할 때 붙은 공백·줄바꿈 제거
NAVER_CLIENT_SECRET = os.getenv("NAVER_CLIENT_SECRET", "").strip()
DART_API_KEY = os.getenv("DART_API_KEY", "").strip()
DATA_GO_KR_KEY = os.getenv("DATA_GO_KR_KEY", "").strip()   # 공공데이터포털 (관세청 수출입)
YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY", "").strip()  # Google Cloud > YouTube Data API v3 (선택)

# NAVER API HUB (네이버 클라우드 플랫폼). 옛 개발자센터(openapi.naver.com) 키는 쓸 수 없습니다.
NAVER_API_BASE = "https://naverapihub.apigw.ntruss.com"


def naver_headers(json_body=False):
    headers = {
        "X-NCP-APIGW-API-KEY-ID": NAVER_CLIENT_ID,
        "X-NCP-APIGW-API-KEY": NAVER_CLIENT_SECRET,
    }
    if json_body:  # POST(검색어 트렌드)에만 붙입니다
        headers["Content-Type"] = "application/json"
    return headers


def raise_for_naver(r):
    """실패하면 네이버가 돌려준 오류 내용까지 보여 줍니다 (401=키 오류, 429=하루 한도 초과)."""
    if not r.ok:
        raise RuntimeError(f"NAVER API HUB 오류 {r.status_code}: {r.text[:300]}")

DB_PATH = os.getenv("DB_PATH", "stock_radar.db")
# 공개 사이트가 받아 올 데이터 파일 주소 (GitHub data 브랜치)
DATA_URL = os.getenv("DATA_URL", "https://raw.githubusercontent.com/entjs/stock-radar/data/stock_radar.db")

# --- 검색량 급증 탐지 (네이버 데이터랩) ---
TREND_LOOKBACK_DAYS = int(os.getenv("TREND_LOOKBACK_DAYS", 1095))  # 약 3년 (주가·매출과 비교하려고 길게)
TREND_REFRESH_HOURS = float(os.getenv("TREND_REFRESH_HOURS", 6))   # 일 단위 데이터라 6시간마다만 받음
TREND_BASELINE_DAYS = int(os.getenv("TREND_BASELINE_DAYS", 28))   # 비교 기준 기간
TREND_Z_THRESHOLD = float(os.getenv("TREND_Z_THRESHOLD", 3.0))    # 표준편차 몇 배 이상
TREND_MIN_CHANGE = float(os.getenv("TREND_MIN_CHANGE", 1.0))      # 평균 대비 +100% 이상
TREND_MIN_LEVEL = float(os.getenv("TREND_MIN_LEVEL", 20))         # 너무 낮은 수치의 잡음 제거

# --- 뉴스량 급증 탐지 ---
NEWS_SPIKE_MULTIPLIER = float(os.getenv("NEWS_SPIKE_MULTIPLIER", 3.0))  # 최근 24시간이 일평균의 몇 배
NEWS_SPIKE_MIN_COUNT = int(os.getenv("NEWS_SPIKE_MIN_COUNT", 10))       # 최소 기사 수
NEWS_BASELINE_DAYS = int(os.getenv("NEWS_BASELINE_DAYS", 7))

# --- 공시 ---
DART_LOOKBACK_DAYS = int(os.getenv("DART_LOOKBACK_DAYS", 3))
DART_ALERT_ALL = os.getenv("DART_ALERT_ALL", "false").lower() == "true"  # 모든 공시 알림 여부
FIN_YEARS = int(os.getenv("FIN_YEARS", 3))  # 분기 실적을 몇 년 전부터 받을지
EXPORT_MONTHS = int(os.getenv("EXPORT_MONTHS", 36))  # 수출 통계를 몇 달 전부터 받을지

# --- 유튜브 (하루 할당량 10,000 단위, 검색 1회 = 100 단위) ---
YOUTUBE_BACKFILL_DAYS = int(os.getenv("YOUTUBE_BACKFILL_DAYS", 14))     # 빠진 날이 있으면 며칠 전까지 채울지
YOUTUBE_DAILY_SEARCHES = int(os.getenv("YOUTUBE_DAILY_SEARCHES", 80))   # 하루 검색 상한 (80회 = 8,000 단위)

# --- 신사업 관련 키워드 ---
NEW_BIZ_NEWS_KEYWORDS = [
    "신사업", "진출", "MOU", "업무협약", "협약", "수주", "공급계약", "인수", "합병",
    "M&A", "지분 투자", "합작", "특허", "임상", "허가", "승인", "신제품", "출시", "양산",
]
NEW_BIZ_DART_KEYWORDS = [
    "단일판매", "공급계약", "타법인주식", "출자증권취득", "신규시설투자", "유형자산취득",
    "영업양수", "합병", "분할", "주요사항보고서", "투자판단관련", "기술도입", "특허권취득",
]
