# 실사용 기록 키트

가상 인물 민지 대신 실제 사람의 메일과 일정과 냉장고로 비서를 돌려 보는 절차입니다. 참여자 2명에서 3명이 7일이면 설명서에 넣을 사례가 나옵니다.

## 1. 준비 (참여자마다 10분)

1. `field/sample`을 `field/이름`으로 복사합니다.
2. `profile.json`에서 이름과 끼니 시각과 지금 냉장고에 든 재료를 고칩니다. `start_clock`은 첫 기록 시각으로 둡니다.
3. 메일과 일정을 사건 파일로 바꿉니다. 장보기 메일이 아닌 메일은 본문을 저장하지 않습니다.

```bash
# 메일 앱에서 장보기 메일을 .eml로 저장해 폴더에 모은 경우
python scripts/ingest.py --eml field/이름/mail --ics field/이름/calendar.ics -o field/이름/events.json
# Gmail을 바로 읽는 경우 (앱 비밀번호 필요 · 읽기 전용으로 엽니다)
NAMKIM_IMAP_PASSWORD=앱비밀번호 python scripts/ingest.py --imap imap.gmail.com --user 주소 --days 7 --ics field/이름/calendar.ics -o field/이름/events.json
```

캘린더는 구글 캘린더 설정의 내보내기나 휴대폰 캘린더 공유로 .ics 파일을 받습니다.

## 2. 기간 나누기

| 기간 | 날짜 | 하는 일 |
| --- | --- | --- |
| 기준선 | 1일차에서 3일차 | 비서 없이 평소대로 지내며 버린 음식만 기록 |
| 비서 | 4일차에서 7일차 | 매일 밤 비서를 돌려 알림을 받고 따를지 정함 |

## 3. 매일 밤 하는 일 (3분)

```bash
python scripts/ingest.py ... -o field/이름/events.json     # 그날 메일과 일정 다시 읽기
NAMKIM_EVENTS=field/이름/events.json NAMKIM_PROFILE=field/이름/profile.json NAMKIM_OUT=field/이름/out \
  python scripts/replay.py --decide ask
```

- `outcomes.csv`에 그날 다 먹거나 버리거나 얼리거나 나눈 재료를 한 줄씩 적습니다. 버린 것은 꼭 적습니다.
- 알림을 받았다면 `feedback.csv`에 기록 ID와 쓸모 있었는지와 따랐는지를 적습니다.

## 4. 끝나고

```bash
python scripts/field_report.py field/이름
```

기준선과 비서 기간의 하루 평균 폐기량과 알림 수와 쓸모 있다고 답한 비율과 미리 경고하지 못한 폐기를 `field_report.json`으로 냅니다.

## 5. 사람 라벨로 정답 다시 매기기

`eval/label_sheet.csv`를 참여자에게 나눠 주고 상황마다 비서가 말해야 하는지 적게 합니다. 비서의 답은 시트에 없습니다. 채운 파일을 `eval/human/이름.csv`로 저장하고 `python eval/score_human.py`를 돌리면 사람끼리의 일치도와 비서와 사람의 일치율과 정답 계산기와 사람의 일치율이 나옵니다. 정답 계산기가 사람 직관과 어긋나는 사례가 나오면 그 사례를 설명서의 한계와 개선 방향으로 씁니다.

## 해석할 때

참여자와 일수가 적어 효과를 증명하지 못합니다. 설명서에는 사례 보고로 쓰고 기준선과 비서 기간의 장보기 양과 일정이 달랐다는 점을 함께 적습니다.
