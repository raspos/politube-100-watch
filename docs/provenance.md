# 재사용·검증 기록

확인일: 2026-12-05 KST. 사용자 정정에 따라 언론사 수는 47개로 고정한다.

| 원본 | 버전 | 적용 |
| --- | --- | --- |
| raspos/bokwatch | 7b7b35845d507fd7c54ce71834501e3dfc2f3547 | data/press.yaml, press_verified.json 원본 복사. vendor/bokwatch/press.py, press_verify.py, dedupe.py 원본 보존. common.py만 경로 호환 어댑터 |
| raspos/gaemi-index | 1770e57cb0c036e13b536ed8236569c4754e3b8e | vendor/gaemi/fetch_gaemi_news.py 원본 보존. PressMatcher, fetch_from_naver, clean_html 호출. 주식 시드·주식 분류·main은 실행하지 않음 |
| raspos/databrew | 작업 시작 시 main | analytics.js 이식. politube 전용 카운터 키와 운영 도메인만 변경 |
| raspos/hacking-watch | 작업 시작 시 main | 소문자 databrew 공통 헤더·WATCH 시리즈 연결·정적 배포 구조 확인 |

뉴스 이식 보강: verified domain만 원출처로 인정. 매체 이름 힌트만으로 허용하지 않는다. 발행시각 누락 시 수집시각으로 대체하지 않는다. URL ID 보존 후 bokwatch 중복 분류를 추가한다. 검색 페이지 100건은 전체 기사량이 아니며 분모로 쓰지 않는다.

정치 이벤트는 data/events.json에 공식 출처 URL을 기록했다. 2024-12-03 비상계엄 선포와 2024-12-14 탄핵소추는 헌법재판소 2024헌나8 결정문, 2025-04-04 인용은 헌재 선고요지, 2025-06-03 대통령선거와 2026-06-03 지방선거는 행정안전부 자료로 확인했다. 선거 결과·사건과 채널 지표 사이 인과관계를 산출하지 않는다.

YouTube 통계: https://developers.google.com/youtube/data/reference/rest/v3/channels

Playboard 자료 범위: https://playboard.co/about

Playboard 약관: https://playboard.co/policies/terms

플레이보드는 과거 조회·구독·슈퍼챗 자료의 존재를 안내하지만, 자동 수집·재배포 권한과 2024년 이후 100개 채널의 완전한 시계열은 확보하지 않았다. 자동 스크래핑을 구현하지 않았으며 재이용 근거가 있는 일별 KRW·KST 자료만 수동 입력받는다. 슈퍼챗의 통화 환산·일자 기준은 원자료별 검증이 필요하다.
