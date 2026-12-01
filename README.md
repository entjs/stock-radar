# 주식 트래픽 레이더 (국내 종목 MVP)

**공개 사이트: https://entjs-radar.streamlit.app/**

관심 종목의 네이버 검색량·뉴스량 변화와 신사업 관련 뉴스·공시를 추적하고, 큰 변화가 생기면 터미널에 알림을 띄우고 대시보드의 "최근 알림" 목록에 남깁니다.

| 신호 | 출처 | 갱신 주기 | 알림 조건 (기본값) |
|---|---|---|---|
| 검색량 급증 | 네이버 데이터랩 | 하루 2회 (데이터 자체가 일 단위) | 최근 28일 평균 대비 +100% 이상, 표준편차 3배 이상 |
| 뉴스량 급증 | 네이버 뉴스 검색 | 30분 | 최근 24시간 기사 수가 평소 하루치의 3배 이상 (최소 10건) |
| 신사업 뉴스 | 네이버 뉴스 검색 | 30분 | 제목·요약에 신사업 키워드 포함 |
| 신사업 공시 | DART | 평일 7–20시, 10분 | 공시명에 공급계약·타법인주식취득 등 포함 |
| 유튜브 반응 (선택) | YouTube Data API | 하루 1번 (지난 하루치) | 알림 없음 — 하루 새 영상 수·조회수를 차트로 |

뉴스량이 가장 "실시간"에 가까운 신호이고, 검색량은 하루 늦게 반영됩니다.

## 1. API 키 발급

1. **네이버 (NAVER API HUB)**: 네이버 클라우드 플랫폼(ncloud.com) 로그인 → 콘솔 → Services → Application Services → **NAVER API HUB** → Application → [Application 등록] → **검색(뉴스)** 와 **검색어 트렌드** API 를 둘 다 선택 → 등록한 앱의 [인증 정보] 에서 Client ID/Secret 복사.
   옛 developers.naver.com 키는 쓸 수 없습니다. 요금·한도는 NAVER API HUB 상품 페이지에서 확인하세요.
2. **DART**: opendart.fss.or.kr → 인증키 신청 (무료, 보통 즉시 발급)
3. **YouTube (선택)**: console.cloud.google.com → 프로젝트 만들기 → API 및 서비스 → 라이브러리에서 **YouTube Data API v3** 사용 설정 → 사용자 인증 정보 → API 키 만들기.
   무료 할당량은 하루 10,000 단위(검색 1회 100 단위)라 종목 16개를 하루 한 번 받기에 충분합니다.
   검색어는 기본으로 `keywords` 를 쓰고, `stocks.json` 에 `"yt_keywords": ["buldak", "불닭볶음면"]` 처럼 따로 정할 수 있습니다.

## 2. 설치 (Windows PowerShell 기준)

```powershell
python -m venv .venv
.venv\Scripts\activate          # Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env          # Mac/Linux: cp .env.example .env  → .env 를 열어 키 입력
pytest -q                       # API 없이 로직 확인
```

## 3. 사용

```bash
python main.py add 에코프로 --keywords "에코프로,에코프로 주가"
python main.py add 한미반도체
python main.py run-once --news-pages 5   # 첫 실행: 뉴스 과거분까지 채우기
python main.py start                     # 상시 실행 (서버나 PC 켜두기)
streamlit run dashboard.py               # 대시보드 (다른 터미널에서)
```

종목을 처음 추가하면 DART 상장사 목록(`corp_codes.json`)을 한 번 내려받습니다. 종목명은 DART 등록명과 정확히 같아야 하며, 6자리 종목코드로 추가해도 됩니다.

## 4. 조정 팁

- 알림이 너무 많으면 `.env` 에서 `TREND_Z_THRESHOLD`, `NEWS_SPIKE_MULTIPLIER` 를 올리세요.
- 신사업 키워드 목록은 `config.py` 의 `NEW_BIZ_NEWS_KEYWORDS`, `NEW_BIZ_DART_KEYWORDS` 에 있습니다.
- 키워드 매칭은 단순해서 "수주 실패" 같은 기사도 걸립니다. 정확도가 필요하면 다음 단계로 LLM 분류를 붙이는 걸 권합니다.
- 뉴스량 급증 탐지는 기준 데이터가 쌓여야 정확해지므로 첫 1주일은 참고만 하세요.

## 구조

```
main.py              작업 정의, 스케줄러, CLI
dashboard.py         Streamlit 웹 대시보드
detector.py          급증 탐지 (순수 함수)
db.py                SQLite 저장, 알림 중복 방지
notifier.py          알림 출력 (터미널)
collectors/          naver_trend.py, naver_news.py, dart.py
tests/               API 없이 도는 테스트
```

## 5. 공개 웹사이트로 운영하기 (무료, PC 꺼도 됨)

```
GitHub Actions (30분마다)  →  수집 → data 브랜치에 stock_radar.db 저장
Streamlit Cloud (공개 주소) →  data 브랜치의 DB 를 읽어 화면 표시 (5분마다 새로고침, 읽기 전용)
```

1. 이 폴더를 GitHub **공개(public)** 저장소에 올립니다. `.env`(키)와 `*.db` 는 올라가지 않습니다.
2. 저장소 **Settings → Secrets and variables → Actions → New repository secret** 에서
   `NAVER_CLIENT_ID`, `NAVER_CLIENT_SECRET`, `DART_API_KEY` 세 개를 추가합니다. 유튜브를 쓰려면 `YOUTUBE_API_KEY` 도 추가합니다.
3. **Actions** 탭 → `collect` → **Run workflow** 로 첫 수집을 실행합니다. 이후 30분마다 자동 실행됩니다.
4. share.streamlit.io 에 GitHub 로 로그인 → **Create app** → 이 저장소, 브랜치 `main`, 파일 `dashboard.py` 로 배포합니다.

추적할 종목은 `stocks.json` 을 고쳐서 GitHub 에 올리면 다음 수집 때 반영됩니다.
공개 사이트에는 API 키가 없으므로 종목 추가·수집 버튼이 숨겨집니다.
