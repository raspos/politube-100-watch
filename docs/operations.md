# 운영·배포

공개 배포: https://politube.databrew.co.kr/ (GitHub Pages, HTTPS 강제).

DNS: Cloudflare CNAME politube → raspos.github.io, proxied=false(DNS only), ttl=1(Auto). 기존 레코드 수정·삭제 없이 신규 등록했다. 2026-12-05 확인: HTTPS 200, HTTP 301 → HTTPS, dashboard.json 200. 인증서 approved. databrew 메인 허브의 서비스 링크도 전용 도메인으로 연결한다.

저장소: https://github.com/raspos/politube-100-watch . 원래 GitHub Pages 주소는 전용 도메인으로 리다이렉트된다. 별도 Sites 미리보기는 소유자 전용으로 유지한다.

검증: 데이터 규칙·수집기 단위 테스트 38개 통과. 브라우저 통합 검증 13개 통과, JavaScript 오류 0. 320·390·768·1920px에서 가로 넘침 없음. 내부 브라우저 연결 장애로 로컬 Chrome·Playwright를 사용했다. 합성 테스트 데이터는 메모리에서만 사용하고 배포 자료에 넣지 않았다.

사용자의 후속 진행 지시에 따라 기존 gaemi-index의 NAVER_CLIENT_ID·NAVER_CLIENT_SECRET을 암호화해 이 저장소의 Actions Secrets로 연결했다. 키 값은 로그·소스·파일에 남기지 않았다. YouTube 키는 미연결 상태이며, 실수집에는 채널 마스터가 필요하다.

기준: 2026-12-05 KST. 실제 수집 채널·기사·발언은 0건이다. 채널 마스터가 아직 없어 라이브 수치 대조·검색 오탐률·발언 추출 정확도는 측정하지 못했다. 자동화와 통계 규칙은 합성 테스트로 검증한다.

사용자 요청에 따라 10개 검토 후보를 docs/channel-candidates.md와 data/review/channel_candidates.json에 정리했다. 공식 YouTube 메타데이터의 ID·표시 이름만 확인했으며 구독자·조회수는 추출하지 않았다. 후보의 정치 성향은 모두 unclassified, 채널 유형은 미확정(null), 활동 상태는 review다. data/channels.json과 공개 집계에는 추가하지 않았다.

표시 제목은 폴리튜브100 WATCH. databrew 허브에서 이재명GPT·이재명 X 트래커와 함께 WATCHDOG 시리즈에 속한다. 기존 WATCH 시리즈와 별도이며 한글·영문 허브에 동일하게 적용한다.

연결 점검: 기존 gaemi-index 수집 모듈로 뉴스 API HUB를 1회 호출해 정상 응답(5개 검색 결과)을 확인했다. 시험 결과는 배포 데이터에 저장하지 않았다. 채널 마스터가 없어 채널별 수집은 계속 대기 상태다.

예약·수동 실행은 시작 시 최신 main을 체크아웃한다. 앞선 실행이 저장한 가공 자료를 대기 중인 실행이 누락해 JSON rebase 충돌을 일으키는 문제를 방지한다.

100개 채널 기준 YouTube 기본 수집량: channels.list 2회 + playlistItems.list 100회 + videos.list 100회 = 약 202 quota units/일(한 채널당 최신 업로드 50개 표본, 페이징 없음). 통계만 수집하면 2회. 재시도·추가 페이지·별도 API는 증가한다. 사용량은 data/processed/usage.json에 기록하며 캐시 적중은 호출량에서 뺀다.

네이버 API HUB 호출 수는 마스터에서 중복 제거한 채널명·진행자·별칭·검색어 개수에 따른다. 쿼리당 최신 100건 검색만 하므로 전체 기사량·완전한 과거 뉴스 아카이브가 아니다. 47개 매체 전체 기사량은 기존 전체 수집 코퍼스를 별도로 입력해야 한다.

초기 월 운영비:

| 항목 | 예상·조건 |
| --- | --- |
| 공개 GitHub 표준 Ubuntu Actions | 러너 요금 0원. 대용량 아티팩트·캐시는 별도 한도 적용 |
| 정적 GitHub Pages | 기존 허브 호스팅 활용, 추가 유료 서버 미구성 |
| LLM 발언 추출 | 0원. 이번 구현은 규칙 기반 후보 추출+검토 |
| YouTube API | 기본 할당량 내 운영 목표. 실제 프로젝트 할당량 확인 필요 |
| 네이버 API HUB | 기존 계약의 사용량·과금 조건 미확인, 금액 산정 불가 |
| 플레이보드 과거 데이터 | 이용 권한·공급 계약 미확보, 금액 산정 불가 |
| Sites·도메인 | 기존 계정·도메인 조건 적용, 신규 결제 없음. 요금제별 사용량 미확인 |

무료 구성으로 검증 가능한 고정 러너·LLM 비용은 월 0원이며 뉴스 API·플레이보드 비용을 포함한 총액은 미확정이다. https://docs.github.com/en/billing/concepts/product-billing/github-actions

일별 실행은 GitHub Actions 예약(00:17 UTC = 09:17 KST), 수동 실행, 소스 변경 시 빌드를 지원한다. 예약 실행의 정확한 시각은 GitHub 지연 영향을 받는다. Secrets 미설정·빈 마스터는 waiting 상태로 기록한다. 수집 실패는 원본 정상값을 지우지 않고 다른 단계와 빌드를 계속한다. 데이터 구조 검증 실패는 배포를 중단한다.

검토 순서: 채널 마스터 입력 → 주요 10개 채널 수집 → YouTube 공개 수치 대조 → 뉴스 관련성 검토 → 직접 발언의 원문·발언자 검토 → 전체 표본 확장. 이 실측 검증이 완료되기 전에는 100채널 수집 완료·NMI 기준 확정·과거 최고 검증 완료로 표시하지 않는다.

저장소에는 원본과 가공 데이터를 분리한다. API 원응답 캐시·키는 공개하지 않는다. YouTube API 데이터 저장·갱신 정책은 운영 전 검토하여 장기 보존 권한과 갱신·삭제 절차를 확정해야 한다. 요청한 2024년 이후 역사는 이번 실행에서 확보하지 않았다.
