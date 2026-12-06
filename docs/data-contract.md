# 데이터 입력 계약

`data/channels.json`에 공식 신원을 대조한 100개 채널을 등록했다. 선정·제외 결정은 `data/review/channel_selection_decisions.json`에 기록한다. 다음 구조의 레코드 배열을 `python pipeline/import_data.py channels <path>`로 입력한다. 테스트용 채널은 tests 안에서만 생성한다.

| 필드 | 형식·규칙 |
| --- | --- |
| channel_id | YouTube UC + 22자, 중복 금지 |
| channel_name, channel_url | 실제 이름, ID가 일치하는 https://www.youtube.com/channel/UC… |
| host_names, aliases | 문자열 배열 |
| political_orientation | progressive / conservative / unclassified |
| classification_sources | {title, url} 배열, 검증 가능한 HTTPS 근거 |
| classification_date | YYYY-MM-DD 또는 null |
| classification_verified, classification_reviewed_by | true + 검토자. 근거·날짜·검토자 중 하나라도 없으면 unclassified |
| channel_type | independent / party / politician / press / broadcaster |
| search_keywords, exclusion_keywords | 문자열 배열. 진행자 이름 단독 매칭은 검토 후보 |
| active_status | active / inactive / review |
| verified_all_time_peak | 선택. {value, source_url, verified:true}. 관측 최고와 별개 |

정당·정치인·신문·방송 공식 채널과 비활성 채널은 본 합계에서 제외하고 별도 목록에 표시한다.

원본: `data/raw/snapshots.json`, `videos.json`, `articles.json`, `superchat.json`, `corpus.json`.

가공: `data/processed/dashboard.json`, status.json, usage.json, quote_extraction_cache.json.

검토: 검증 완료 발언은 `data/review/quotes.json`, 미검증 후보는 Git에서 제외한 `data/review/quote_candidates_private.json`에 보관한다. 발언 증거의 짧은 발췌는 배포 JSON에 넣지 않는다.

발언 레코드는 quote_id, speaker_name, channel_id, quote_text, context_summary, topic, spoken_at, published_at, source_name, source_url, related_articles, extraction_confidence, verification_status를 보존한다. 확장 필드 speaker_role=host, speech_venue, spoken_time_precision, source_type=news, evidence_article_id, attribution_verified, reviewed_by, reviewed_at, speech_event_id를 사용한다. 영상 분석은 구현하지 않았다.

## 검토 적용

`python pipeline/review.py articles <decisions.json> --reviewer <name>`

기사 결정: 기존 id, channel_ids, verification_status=verified/rejected. 기존 수집 후보만 수정한다.

`python pipeline/review.py quotes <decisions.json> --reviewer <name>`

발언 결정: 기존 quote_id, speaker_name, channel_id, context_summary, topic, spoken_at 또는 null, spoken_date_verified, attribution_verified, evidence_excerpt, verification_status. 공개 발언자는 채널의 검토된 host_names와도 일치해야 한다. 직접 인용 문자열은 변경할 수 없다. 원문에서 발언자와 직접 인용을 확인한 짧은 발췌를 증거로 제공한다. 기사와 채널의 연결도 검토를 통과해야 한다. 발언일 미확인은 null. 보도일을 발언일로 복사하지 않는다. 같은 발언의 관련 기사 통합은 같은 발언일 또는 명시적 speech_event_id가 있을 때만 적용한다.

## NMI

`data/config.json`의 nmi_baseline은 검증 전 null. 설정은 {start,end,verified,registry_sha256,method_id}.

`python pipeline/import_data.py corpus <path>`로 기존 47개 매체 전체 수집 코퍼스의 일별 집계를 연결한다. 검색 결과로 분모를 만들지 않는다.

코퍼스: {registry_sha256,method_id,continuity_verified,daily:[{date,complete,outlets_count:47,total_unique_articles,article_ids}]}.

registry_sha256은 press.yaml + press_verified.json 원본 바이트의 SHA-256. article_ids는 분자와 동일한 중복 제거 ID 체계이며 일별 수량과 일치해야 한다. 분자 관련 기사 ID는 분모 기사 집합의 부분집합이어야 한다. 기준·현재 기간 모든 일자가 완전해야 한다. 2025년을 우선 검토하되 연속성이 없으면 공통 수집 기간을 별도 지정한다.

기간 기사 비중 = 기간 전체 관련 고유 기사 수 / 기간 전체 고유 기사 수. 일별 비중을 단순 평균하지 않는다. 전체·그룹 합계도 기사 ID 합집합을 사용한다. 기준 비중이 0이면 N/A.

뉴스 7·30일 절대량의 완전성 표시는 `data/raw/news_coverage.json`의 complete_dates에서 별도로 확인한다. 현재 키워드 검색만으로는 완전한 기사량을 주장하지 않는다.

## 슈퍼챗

`python pipeline/import_data.py superchat <path>`.

일별 레코드: {channel_id,date,amount,currency:"KRW",period_timezone:"Asia/Seoul",complete:true,verified:true,permission_reference,source_url}. 30일 중 하루라도 없으면 N/A. USD·UTC 자료를 자동 환산하거나 날짜를 임의 변경하지 않는다. 원화·한국 날짜 기준 자료가 없으면 N/A.

## 시계열·정밀도

정확히 7·30일 전 스냅샷이 있어야 증감을 계산한다. 인접 날짜로 보간하지 않는다. 구독자 합계는 중복 구독자 포함. 기간 조회수는 공개 누적 조회수 차이이며 삭제 등으로 음수가 되면 N/A. 최근 업로드 영상은 채널별 최대 50개 표본이다. 일간 수집이 쌓여야 월간 완전 합계를 표시한다.

## 관측 뉴스와 외부 선정 수치

뉴스 일·7일·30일 건수, 매체 수, 직접 인용 기사 수, 채널 점유율과 그룹 합계는 원문 관련성 검토를 마친 고유 기사 표본에서 계산한다. 전체 생산량 분모 없이도 표시하되 정식 NMI와 분리한다. 동일 범위의 직전 기간이 검증되지 않으면 증감률은 null.

selection_observation={subscribers,source_url,source_date,collected_at,precision,used_for:selection_only}. 외부 순위 수치는 API snapshots에 넣지 않는다. 최초 선정 기준일은 2026-12-06. 같은 날짜라도 출처별 갱신 시각·반올림 차이가 있으며 전체 시장의 완전 표본을 뜻하지 않는다.

YouTube snapshots/videos는 공개 Git 원본이 아니라 최근 358일의 단기 상태다. dashboard.json·API/외부 대조 값도 Git에서 제외한다. CI는 7일 만료 관측 자료를 복원하고 만료값을 먼저 제거한다. public row의 total_views, video_count는 API 원수치다. 합산·파생 지표는 운영자가 확인한 예외 범위에서 활성화하며, 보존은 복원본까지 최대 365일이다. 승인 범위가 없는 경우 해당 지표는 null이다.
