# 폴리튜브100 WATCH

databrew WATCHDOG 시리즈의 정치·시사 유튜브 현황판. 47개 매체 원본 레지스트리와 기존 WATCH 수집 모듈을 재사용한다. 공식 채널명·ID를 대조한 100개를 등록했다. 외부 명시적 분류는 진보 29·보수 50·분류 유보 21개다. 선정 자료의 구독자 관측값과 YouTube API 실측은 분리한다.

```powershell
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python pipeline/update.py --collect
node tools/serve.mjs
```

운영 환경변수: `YOUTUBE_API_KEY`, `NAVER_CLIENT_ID`, `NAVER_CLIENT_SECRET`(gaemi-index와 동일한 API HUB 키). `.env`는 자동 탐색하지 않는다. 키는 환경변수 또는 GitHub Secrets로만 공급한다. API 오류 로그에는 응답 본문·URL·키를 기록하지 않는다.

구현: OVERVIEW / CHANNELS / TRENDS / MONEY / MEDIA / QUOTES / EVENTS, 객관적 통계 정렬·성향 필터·검색·CSV/JSON, 채널 상세, 이벤트 선, 일간·월간 조회수, 검토된 인용문 검색, 수집 상태 및 NMI 산식, 일별 수집·캐싱·실패 시 이전 데이터 유지.

발언 추출기는 기사 제목·피드 요약의 실제 인용문을 검토 후보로 추출한다. 자동 발언자 확정·가짜 인용·영상 분석은 하지 않는다. 공개에는 원문·발언자·기사 관련성의 명시적 검토가 필요하다.

입력·검토 절차: [docs/data-contract.md](docs/data-contract.md). 출처와 이식 버전: [docs/provenance.md](docs/provenance.md). 운영 및 비용: [docs/operations.md](docs/operations.md).

초기 검토 자료(Phase 1 이력): [공식 채널 ID를 확인한 10개 후보](docs/channel-candidates.md). 후보는 정치 성향·채널 유형·집계 포함 여부를 확정하지 않은 별도 검토 목록이며 Phase 2 선정 결과와 구분해 보존한다.

뉴스 시험 수집: [검수 보고서](docs/news-pilot.md). `python pipeline/pilot_news.py --display 20`은 환경변수의 뉴스 키를 사용해 최대 10개 후보의 채널명·진행자를 검색한다. 미검증 제목·요약·인용문은 Git에서 제외한 `data/review/news_pilot_private/`에만 저장하며, 공개 자료에는 요약 건수만 포함한다. Phase 2에서는 원문을 대조한 기사와 발언을 본 수집으로 이관했다. 원문 미확인 자료는 공개 지표와 NMI에 넣지 않는다.

`python tests/browser_check.py`는 Playwright와 로컬 Chrome이 있을 때 데스크톱·모바일·메뉴·정렬·검색·상세를 검증한다. 테스트 가상 데이터는 메모리에서만 응답을 가로채며 배포 산출물에 기록하지 않는다.

Phase 2: [운영 현황·키 설정](docs/operations.md), [경쟁 서비스·과거 데이터 접근 조사](docs/research.md), [공통 디자인 적용](DESIGN.md).

운영자가 확인한 예외 승인에 따라 YouTube 합계·파생지표를 활성화했다. 보존 허용 상한은 복원본을 포함해 365일이며 관측 상태 358일·복원 자료 7일로 관리한다. 공개 Git에는 API 통계·대조 값·실측 화면 캡처를 보존하지 않는다. [보존·합산 정책](docs/youtube-policy.md).
