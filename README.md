# 아이폰 프로 매입 대시보드

**단가표 가격 = 우리가 매입하는 가격(살 때 낼 수 있는 상한).** 우리가 파는 가격이 아니다.

## 보는 법
- 사이트(폰·친구도 가능): https://s20n9x-spec.github.io/iphone-buy-board/
- 탭: 단가 이하 / 5만 이내 / 흥정 필요(15만 이내) / 단가 문의(고장) / 미끼 의심
- 카드의 `문의함`, `구매함`, `패스` 표시는 이 브라우저에 저장된다

## 자동 실행 (클라우드, Mac 꺼져 있어도 됨)
- GitHub 예약이 5분마다 깨우고, 이번 시간에 아직 갱신 안 됐으면 그때 돈다 (그래서 매시 정각~십몇 분 사이 한 번). 아닌 회차는 10초 안에 끝남
- Mac이 켜져 있으면 LaunchAgent `local.junggo-phone.kick` 이 매시 정각에 한 번 더 깨워서 정시에 맞춘다 (번개장터 요청은 클라우드에서만). `local.junggo-phone.awake`(caffeinate -s)가 충전 중엔 Mac을 안 재움
- 사이트는 `gh-pages` 브랜치(커밋 하나만 덮어씀)에서 GitHub Pages 로 나간다
- 같은 데이터를 `board.json`(https://s20n9x-spec.github.io/iphone-buy-board/board.json)으로도 올린다. 매입장부 사이트(maeip-ledger.pages.dev)의 '매입보드' 탭이 이걸 읽는다
- 실행 기록: https://github.com/s20n9x-spec/iphone-buy-board/actions
- 매물 기록(`data/state.json`)은 Actions 캐시에 이어서 저장된다. 단가표 시트 ID는 저장소 비밀값 `SHEET_ID` (코드에는 없음). Mac에서 돌릴 땐 `sheet_id.txt`
- 판매완료·예약중·삭제된 매물은 지움: 단가 이하·5만 이내·단가 문의는 갱신 때마다, 흥정 필요는 3시간마다 확인. 검색 결과에 판매완료로 나와도 바로 지움
- 번개장터가 응답을 안 하면 그 회차는 판매 확인을 건너뛴다 (멀쩡한 매물을 지우지 않게)
- 단가 이하 새 매물이 뜨면 디스코드로 보냄 (저장소 비밀값 `DISCORD_WEBHOOK` 에 웹훅 주소. 없으면 안 보냄). 같은 매물은 한 번만, 전송 실패하면 다음 회차에 다시
- 코드를 고치면 이 폴더에서 `git commit` 후 `git push` 하면 다음 회차부터 반영

## 끄기 / 켜기 / 지금 바로
```bash
.tools/gh workflow disable watch.yml -R s20n9x-spec/iphone-buy-board
```
```bash
.tools/gh workflow enable watch.yml -R s20n9x-spec/iphone-buy-board
```
```bash
.tools/gh workflow run watch.yml -R s20n9x-spec/iphone-buy-board
```
- 예전 Mac 자동 실행 설정은 `mac-backup/` 에 보관 (지금은 꺼져 있음. 클라우드와 같이 켜지 말 것)

## 설정 (watch.py, scan.py 위쪽)
- `NEAR` / `FAR` 단가보다 얼마까지 비싼 걸 '비슷'(5만) / '흥정 필요'(15만)로 볼지
- `QUIET` 쉬는 시간
- `BUYER_FEE` 번개장터 수수료 (임시로 3.5%. 실제 요율로 고칠 것)
- 단가표는 매번 구글 시트에서 새로 읽는다

## 당근

`karrot_mac.py` 가 2시간마다 역삼·잠실·성남·경기광주 매물을 가져온다. 지역과 반경은 `AREAS` 에서 바꾼다. 당근이 막으면(403/429) 우회하지 않고 하루 쉰다. 당근이 클라우드 접속은 받지 않아 이 Mac의 launchd(local.junggo-phone.karrot)가 돌린다. 바로 돌려 보기: `python3 karrot_mac.py --force`

## 사진 확인

`photo_check.py` 는 단가 이하·5만 이내 새 매물의 사진을 모아 준다. 이 Mac의 클로드 예약 작업이 매시간 사진을 보고 `photos.json` 에 결과를 적는다.
