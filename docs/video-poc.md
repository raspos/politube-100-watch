# 공개 YouTube URL 영상 분석 실험

2026-12-07 KST 기준 내부 기술 검증이다. 기사 원문·검증 발언 파이프라인과의 연결은 기사 인용문 비교에 한정한다. 수집 워크플로와 공개 발언 데이터에는 연결하지 않았다.

## 입력과 표본

Gemini Interactions API에 공개 YouTube 영상 URL을 전달한다. 비공개 및 일부 공개 영상은 공식 기능의 입력 대상에서 제외된다. 공개 URL 기능은 미리보기이며 제공 범위와 요금은 바뀔 수 있다. 동영상 파일을 내려받거나 복제하는 대신 공식 URL 입력 기능을 사용한다. 동기 API 요청의 `store=false`로 Interactions 서버 측 상태 저장을 끈다. 이는 일반적인 API 데이터 처리·오남용 감시 정책과는 별도인 저장 설정이다. [Gemini 영상 이해](https://aistudio.google.com/docs/video-understanding#youtube), [Interactions 저장 기간](https://aistudio.google.com/docs/interactions-overview#data-storage-retention), [Gemini 서비스 약관](https://aistudio.google.com/docs/terms).

기존 100개 채널 중 10개에서 재생 가능·채널 ID·길이를 대조한 12개 영상을 사전 지정했다. 원영상 길이는 30초부터 3시간 5분 41초까지다. 목록에는 뉴스공장과 새날의 장시간 인터뷰, 가로세로연구소의 복귀 방송·짧은 대조 영상, 7개 채널의 공개 클립이 있다. 짧은 클립과 전체 장시간 방송을 먼저 테스트하고, 3시간에 가까운 방송은 지정 구간만 분석한다. [표본과 기사 참조](../data/review/video_poc_samples.json).

| 실행 | 내용 |
| --- | --- |
| `python tools/video_poc.py --sample pilot` | 채널 2개, 41초 대화와 28분 27초 방송. 이 명령 자체는 API를 호출하지 않음 |
| `python tools/video_poc.py --sample balanced --execute` | 10개 채널의 28분 27초 방송 1개와 4분 이하 구간 9개. 완료 영상은 건너뜀 |
| `python tools/video_poc.py --sample all --execute` | 최대 12개 표본. 저장 장부의 남은 비용 안에서 실행 |
| `python tools/video_poc.py --human-review <비공개 검수파일>` | 해당 영상의 수동 검수 라벨로 정확도 분자·분모를 가공 |

실행 시 기존 운영 장부 `data/processed/ai_usage.json`에 다른 기사 추출·평가 비용과 함께 예약·사용량을 기록한다. 두 작업을 직렬로 실행한다. 모델 자격증명은 실행 환경의 `GEMINI_API_KEY`만 읽는다. 코드 변경이나 기사 모델과 독립된 요금 한도를 만들 필요가 없다.

## 비용

`gemini-3.5-flash-lite`의 유료 기준 모델 입력은 100만 토큰당 $0.30, 출력은 $2.50이다. 공식 정적 처리 가이드의 약 100·300토큰/초는 입력 해상도에 따라 시간당 약 $0.108·$0.324에 해당한다. 출력, 추론, 실제 API 청구는 별도다. YouTube URL 입력은 현재 미리보기에서 무료로 안내되지만, 계산에는 모델 토큰 사용량을 유료 정가로 잡는다. 실제 청구액은 계정 청구 장부에서 확인한다. [Gemini 가격표](https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite), [영상 토큰 기준](https://aistudio.google.com/docs/video-understanding#technical-details-video).

두 파일럿 호출의 보수적 예약 합계는 $0.177387이다. API가 클립 구간만 사용하더라도 요청 전에 원본 길이의 높은 해상도 입력량과 최대 출력으로 예약한다. 영상 길이가 입력 한도를 넘을 때 예약은 모델의 입력 한도까지다. 월 $10 및 일 $1 상한의 남은 액수를 넘기면 호출하지 않는다. 응답의 토큰 수로 정가 환산한 비용을 집계하며 사용량을 못 받은 요청은 예약액을 유지한다. [모델 입력 한도](https://aistudio.google.com/docs/models/gemini-3.5-flash-lite).

## 평가와 결과 파일

API 수락률, 소요 시간, 유효 범위에 들어온 발언 후보 수, 처리한 영상 시간당 토큰 정가 환산 비용을 기록한다. 음성을 듣고 비교하지 않은 단계에서는 한국어 인식·발언자·타임스탬프의 정확도는 결측이다. 공개 기사 연결은 같은 방송·보도일·화자가 확인된 항목으로 제한한다. 기사와 모델의 문자열이 같아도 음성 실측을 대신하지 않는다.

사람이 실제 재생을 듣고 `video_id`, `segment_index`(0부터), `speaker`, `start`(원영상 시각의 초), `text`, `reviewer_type: "human"`을 비공개 JSON에 기록하면 문자 오류로 한국어 전사, 확인된 이름으로 발언자, 시작 시각 2초 이내 일치로 타임스탬프를 비교한다. 동일 인용은 유니코드 정규화와 연속 공백 정리 후 비교한다. 사람이 표기하지 않은 항목은 정확도 분모에서 제외한다. 목적 표집이므로 모델 전체 성능으로 일반화하지 않는다.

추출된 짧은 미검증 텍스트는 Git에서 제외된 `.cache/phase4-video-poc-private/`에 보관한다. 영상 전체 자막·음원·비공개 정답 검수표는 공개하지 않는다. 실험 결과 파일에는 영상 ID·길이·구간·상태·비용과 집계만 기록한다. 영상 출처를 분석할 수 있다는 기술적 가능성이 공개 서비스에서의 영상·자막·발언 재사용 권한을 부여하지는 않는다. 운영 적용 시에는 출처별 이용 조건과 인용 범위를 별도로 검토한다. [YouTube 이용약관](https://www.youtube.com/t/terms), [Gemini 생성물 이용 조건](https://aistudio.google.com/docs/terms#use-generated).
