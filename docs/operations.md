# 운영·배포

공개 서비스: https://politube.databrew.co.kr/ · 저장소: https://github.com/raspos/politube-100-watch

## Phase 2 현황 · 2026-12-06 KST

공식 채널 신원과 선정 구독자 관측값을 확인한 100개를 등록했다. 외부 명시적 분류는 진보 21·보수 42·분류 유보 37개다. 선정 자료 기준일은 2026-12-06이며 API 실측과 분리한다. 진보·보수 각각 50개 목표에는 미달한다.

100개 채널의 112개 검색어로 네이버 API HUB 수집을 실행했다. 기존 20검색·400결과 시험 자료도 재사용했다. 관련성 검증 기사와 발언의 최신 건수·범위·호출량은 `data/processed/dashboard.json`, `docs/phase2-status.json`에서 확인한다. 47개 언론사 화이트리스트는 변경하지 않았다.

일·7일·30일 뉴스언급 건수, 언급 매체 수, 직접 인용 기사 수, 채널 점유율과 그룹별 언급량을 공개한다. 원문을 확인하지 못한 기사·발언은 제외한다. 표본의 직전 기간 완전성이 검증되지 않았으므로 증감률은 N/A. 전체 기사량 분모와 기준 기간이 없는 정식 NMI도 N/A다.

## YouTube API 키

사용자가 이 저장소의 Actions Secrets에 YOUTUBE_API_KEY를 등록했다. 인증·수집 결과는 data/processed/youtube_collection.json에서 확인한다. 키 값을 읽어 오거나 다른 저장소로 이전하지 않는다.

1. [Google Cloud Console](https://console.cloud.google.com/)에서 이 서비스에 사용할 프로젝트를 선택하거나 생성한다.
2. APIs & Services → Library → YouTube Data API v3 → Enable.
3. APIs & Services → Credentials → Create credentials → API key. API restrictions에서 YouTube Data API v3만 허용한다. 서버에서 호출하는 Actions 키에 브라우저 HTTP referrer 제한을 적용하면 동작하지 않는다.
4. [저장소 Actions Secrets](https://github.com/raspos/politube-100-watch/settings/secrets/actions) → New repository secret → 이름 `YOUTUBE_API_KEY`로 저장한다. 키 값을 이슈·커밋·채팅에 넣지 않는다.
5. Actions → politube-daily → Run workflow → collect=true. 첫날부터 최근 358일의 일별 snapshots와 채널별 최신 50개 영상 표본을 축적한다. 운영자가 확인한 예외 승인 범위에서 합산·파생 지표와 최대 365일 보존을 적용한다.

[공식 인증 안내](https://developers.google.com/youtube/data/guides/authentication), [현재 할당량 안내](https://developers.google.com/youtube/data/guides/quota_and_compliance_audits). 100개 기준 channels.list 2 + playlistItems.list 100 + videos.list 100 = 기본 약 202회·202 units/일. 업로드 목록이 채널 영상 수보다 부족한 경우에만 해당 채널의 공개 search.list로 대조한다. search는 별도 기본 100회/일 버킷이며 일반 API 기본 10,000 units/일과 구분한다. 누락 채널·실패·캐시·업로드 보충 페이지에 따라 실제 호출 수는 달라진다. 공개되지 않은 영상은 건너뛰고 다음 업로드 페이지에서 최대 50개 공개 영상을 확보한다.

## 자동 갱신과 Pages 오류 수정

매일 09:17 KST(00:17 UTC) 예약 실행, 수동 수집, 소스 push 빌드를 지원한다. 예약 시각에는 GitHub 지연이 있을 수 있다. 키 미설정·API 오류는 이전 정상 자료를 유지하며 다른 단계를 계속한다. 구조 검증 실패는 배포를 중단한다.

실패 실행 47503060138·47503436938은 테스트·빌드·아티팩트 업로드 후 deploy-pages가 실패했다. 오류 상세는 null이었다. Pages 환경은 main 브랜치 배포를 허용했지만 워크플로의 배포 작업에 github-pages 환경이 선언되지 않았다. 공식 구성에 맞춰 빌드·업로드와 배포 작업을 분리하고 needs, environment, 배포 URL과 전용 concurrency를 선언했다. 수정 실행 [47596200208](https://github.com/raspos/politube-100-watch/actions/runs/47596200208)은 성공했다. 원인을 GitHub 내부 장애로 단정하지 않는다.

권한은 contents:write, pages:write, id-token:write. 아티팩트 경로는 dist. 실행 시작 시 최신 main을 체크아웃해 앞선 자동 데이터 커밋을 포함한다. 데이터 커밋은 뉴스·검증 발언·수집 진단만 보존한다. YouTube 통계·대조 값·dashboard.json은 Git에서 제외하고, 최근 358일 관측만 7일 만료 Actions 자료로 복원한다. Pages 아티팩트는 1일 만료한다. 키·API 원응답·기사 전문·미검증 발언 후보도 Git에서 제외한다.

Cloudflare의 기존 CNAME politube → raspos.github.io, DNS only, TTL Auto 및 GitHub Enforce HTTPS는 유지했다. databrew 허브의 WATCHDOG는 이재명GPT·이재명 X 트래커·폴리튜브100 WATCH로 연결한다. 별도 소유자 전용 Sites 미리보기는 본 공개 운영과 구분한다.

## 원문·발언 검토

자동 관련성 검토는 1회 최대 20개 기사 원문 요청, 정확한 등록 매체 도메인과 기사 본문 내 공식 채널명·검토된 별칭을 확인한다. 일반 페이지·메뉴·관련 기사 영역은 증거로 쓰지 않으며, 원문 추출 실패·진행자 이름만 일치·짧고 모호한 이름은 검토 대기다. 기사 본문은 요청 중 대조한 뒤 해시만 남긴다. 동일일 실패 기사를 반복 요청하지 않는다.

발언 자동 공개는 하지 않는다. 발언자=검토된 진행자, 원문 직접 인용, 기사와 채널의 관련성, 날짜 또는 결측과 주제·맥락을 별도 확인한다. 출연자의 말을 진행자의 말로 바꾸지 않는다. 미확인 발언일은 null, 날짜만 확인된 경우 시각을 표시하지 않는다. 기사 전문을 공개 저장소·웹에 재배포하지 않는다.

## 검증·비용·미확보 구간

단위·회귀 테스트 70개, Chrome 브라우저 통합 검증 17개. 공식 ID·이름 100개, 성향 충돌, 분류 유보 전체 포함, 중복·동명이인·표본 뉴스와 NMI 분리, 원문 영역·발언자·인용 경계·결측/0, 실제 발언 검색, 다크 모드, 320·375·390·768·1440·1920px 화면을 점검한다. 가상 데이터는 메모리 테스트에만 사용한다.

| 비용 | 월 예상·조건 |
| --- | --- |
| 공개 저장소 표준 Ubuntu Actions·정적 Pages | 추가 유료 서버 미구성, 표준 러너 비용 0원. [공식 과금 기준](https://docs.github.com/en/billing/concepts/product-billing/github-actions) |
| LLM | 호출 0회·0원, 규칙 후보 추출과 원문 검토 |
| YouTube | 인증·실측 연결 완료. 일반·검색 할당량은 별도 장부로 기록하며 실제 잔여량은 Cloud Console에서 확인 |
| 네이버 API HUB | 매일 정상 실행 시 112검색·월 30일 3,360회 예상. 기존 계약 단가 미확인으로 금액 미정 |
| Playboard | 공급·재이용 계약 미확보, 비용 미정 |

확정 가능한 추가 서버·러너·LLM 비용은 월 0원이며 API 계약을 포함한 총액은 미정이다. usage.json의 호출 로그를 청구서로 해석하지 않는다. 재시도·수동 실행은 예상 호출량에 추가된다.

2024-01 이후 Playboard 월별 구독자·조회수·슈퍼챗과 역대 최고값은 미확보다. [접근·경쟁 서비스 조사](research.md)를 참조한다. 역산·합성·인접일 보간을 하지 않는다. 2026-12-06 운영자가 예외 승인과 365일 보존 허용을 확인해 합계·파생지표를 활성화했다. 자세한 범위는 [YouTube 보존 정책](youtube-policy.md)을 참조한다.

## 실측 연결 검증 · 2026-12-06

100개 채널의 구독자·누적 조회수·공개 영상 수를 모두 확보했다. 최신 공개 영상 표본은 4,895개다. 실제 영상 수가 50개 미만인 4개 채널과, 업로드·검색 API 모두 추가 공개 영상을 확인하지 못한 1개 채널(49개 표본)을 구분했다. 빈 레코드를 만들지 않았다. 외부 선정 관측과 현재 API 원수치 100개를 대조했으며 한 채널의 이름은 영문 병기 차이다.

완료된 실행 장부의 YouTube 요청은 408회(일반 407, 검색 1), 수집 HTTP/API 오류는 0건이다. 최초 취소 점검의 호출량은 완료 장부에 포함하지 않으며 프로젝트 실제 잔여량은 API 응답으로 확인할 수 없다. 공개 실측 화면 검사 7개 통과, 배포 JSON과 Pages 아티팩트 해시 일치, 소스·HTTPS·보존 만료 설정을 대조했다. [최종 검증 실행](https://github.com/raspos/politube-100-watch/actions/runs/47605019438). 상세 진단은 youtube-validation.json에 기록한다.

## 예외 승인 적용 · 2026-12-06

운영자의 확인에 따라 합계·파생지표를 활성화했다. 보존 허용 상한은 복원본을 포함해 365일이며, 관측 상태 358일·만료형 복원본 7일과 처리 시간 여유를 적용한다. 실제 합계는 공개 operating-status.json에서 확인한다. 영구 Git 이력에 API 합계 원값을 남기지 않는다. 이전 검증 기록의 합산 보류는 예외 승인 적용 전 상태다.

## 성향 정정 · 2026-12-06

강성범TV는 운영자 정정 요청과 아시아경제·매일신문 원문을 대조해 진보로 확정했다. 분류 근거·확인일·검토자를 채널 마스터에 기록했다. 현재 진보 22·보수 42·유보 36개다. 유보 채널 37개의 기존 근거 필드를 재검토했으며 모두 비어 있었다. 추가 발견한 KISDI 연구 보고서는 원문 접근이 403으로 차단돼 검색 미리보기만으로 분류를 적용하지 않았다.
