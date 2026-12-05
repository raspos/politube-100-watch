# 10개 채널 검토 후보

2026-12-05 KST. 공식 YouTube 페이지의 채널 ID와 표시 이름을 현재 HTTP 응답에서 대조했다. 이 목록은 순위·확정 표본·정치 성향 분류가 아니다. 모든 후보는 `unclassified`, `active_status=review`, `channel_type=null`이며 본 집계와 수집 대상에 넣지 않았다.

기존에 검토된 100개 채널 마스터를 대체하지 않는다. YouTube API 키는 기존 프로젝트와 저장소에서 찾지 못해 공개 통계 스냅샷은 수집하지 않았다. 검색 결과에 나타난 구독자 수를 API 실측값으로 옮기지 않았다.

| 채널 | 진행자 검토용 이름 | 검토 사항 | 공식 원문 |
| --- | --- | --- | --- |
| 김어준의 겸손은힘들다 뉴스공장 | 김어준 | 운영 주체·집계 대상 여부 검토 | [공식 채널](https://www.youtube.com/channel/UCAAvO0ehWox1bbym3rXKBZw) |
| 김용민TV | 김용민 | 동명이인 김용민 의원 기사와 구분 | [공식 채널](https://www.youtube.com/channel/UCljnbFCt-4doBr7wtEIIbbw) |
| 박시영TV | 박시영 | 주식회사 박시영의 채널·집계 대상 여부 검토 | [공식 채널](https://www.youtube.com/channel/UCIMv9bOOGWGIfg6wPcRLItQ) |
| 이동형TV | 이동형 | 미르미디어 운영·집계 대상 여부 검토 | [공식 채널](https://www.youtube.com/channel/UCd4BxCKyMHG2J0X1SerTPaQ) |
| [공식] 새날 | 권현문 | 주요 진행자 최신 편성과 운영 주체 확인 | [공식 채널](https://www.youtube.com/channel/UCu1FzjrHosuKGvgIx8oBi8w) |
| 성창경TV | 성창경 | 기존 방송사 공식 채널과 개인 채널 구분 | [공식 채널](https://www.youtube.com/channel/UCFWIofVBqseX6Bmd9Dn7kgg) |
| 고성국TV | 고성국 | 운영 주체·정당 공식 채널 해당 여부 검토 | [공식 채널](https://www.youtube.com/channel/UCM8BcGB6BWKq3utIMhGKnUA) |
| 배승희 변호사 | 배승희 | 공동 진행자와 출연자를 구분해 추가 검토 | [공식 채널](https://www.youtube.com/channel/UC8SZ88GQa9XWwZxLNibO3ug) |
| 신인균의 국방TV | 신인균 | 신인균의 군사TV·국방홍보원 채널과 구분; 안보 전문 범위 검토 | [공식 채널](https://www.youtube.com/channel/UCbgqDFODvh-q38ouzoKKkVA) |
| [팟빵] 최욱의 매불쇼 | 최욱 | 팟빵 제작 프로그램; 시사·예능 혼합 범위와 채널 유형 검토 | [공식 채널](https://www.youtube.com/channel/UCMYhq9OyGI5UEz_NTAoHY7A) |

## 입력 전 확인

1. 후보별 집계 포함 여부와 채널 유형을 결정한다. 신문·방송사 및 정당·정치인 공식 채널은 별도 집계로 분리한다.
2. 진행자·별칭·동명이인 제외 조건을 검토한다. 진행자 열은 검토용 이름이며 출연자 전체 목록이나 확정 편성을 뜻하지 않는다.
3. 정치 성향은 검토 근거·검토자·분류일을 갖춘 별도 마스터가 없으면 계속 unclassified로 둔다.
4. 확인된 후보만 data/channels.json에 정식 입력한다. 후보 JSON은 channel_type=null이라 정식 마스터 입력 검증을 통과하지 않도록 구성했다.
5. raspos/politube-100-watch의 Actions Secrets에 YOUTUBE_API_KEY가 등록되면 정식 마스터의 active 채널만 API 수집한다.

기계 판독 자료: [channel_candidates.json](../data/review/channel_candidates.json).
