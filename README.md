# 아이폰 프로 매입 대시보드

**단가표 가격 = 우리가 매입하는 가격(살 때 낼 수 있는 상한).** 우리가 파는 가격이 아니다.

## 보는 법
- 사이트(폰·친구도 가능): https://s20n9x-spec.github.io/iphone-buy-board/
- 이 Mac에서: `open ~/Projects/junggo-phone/dashboard.html` (바탕화면 `중고폰매입` 폴더 안에도 있음)
- 탭: 단가 이하 / 단가와 비슷(3만원 이내 비쌈) / 단가 문의(고장) / 미끼 의심
- 카드의 `문의함`, `구매함`, `패스` 표시는 이 브라우저에 저장된다

## 자동 실행
- 매시간(매시 7분) `watch.py`가 돈다. 새벽에도 돈다 (쉬게 하려면 watch.py 의 `QUIET`)
- 돌 때마다 `site/` 저장소(github.com/s20n9x-spec/iphone-buy-board, 공개)에 index.html 로 올린다. 커밋은 하나만 덮어써서 기록이 쌓이지 않음
- GitHub 로그인은 `.tools/gh` 가 Mac 키체인에 저장. 풀리면: `.tools/gh auth login --web` 
- 단가 이하 새 매물이 뜨면 Mac 알림
- 판매완료·예약중·삭제된 매물은 지움: 단가 이하·5만 이내·단가 문의는 갱신 때마다, 흥정 필요는 3시간마다 확인. 검색 결과에 판매완료로 나와도 바로 지움
- 잠 방지: LaunchAgent `local.junggo-phone.awake` 가 `caffeinate -s` 를 돌려서 **충전기 꽂힌 동안** 맥이 잠들지 않는다 (화면은 꺼짐). 뚜껑을 닫으면 잠든다. 배터리일 땐 평소처럼 잠
  - 잠 방지 끄기: `launchctl bootout gui/$(id -u)/local.junggo-phone.awake`
- 로그: `logs/watch.log`, 에러: `logs/watch-error.log`
- 매물 기록: `data/state.json`

## 끄기 / 켜기
```bash
launchctl bootout gui/$(id -u)/local.junggo-phone.watch
```
```bash
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.junggo-phone.watch.plist
```
지금 바로 한 번 돌리기:
```bash
python3 ~/Projects/junggo-phone/watch.py --force
```

## 설정 (watch.py, scan.py 위쪽)
- `NEAR` 단가보다 얼마까지 비싼 걸 '비슷'으로 볼지 (기본 3만원)
- `NOTIFY_MIN` 알림 기준 (기본 0 = 단가 이하)
- `QUIET` 쉬는 시간
- `BUYER_FEE` 번개장터 수수료 (임시로 3.5%. 실제 요율로 고칠 것)
- 단가표는 매번 구글 시트에서 새로 읽는다
