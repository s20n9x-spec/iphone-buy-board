#!/usr/bin/env python3
"""
번개장터 아이폰 프로 매물 스캐너

※ 단가표 가격 = "우리가 매입하는 가격(살 때 낼 수 있는 상한)". 우리가 파는 가격이 아니다.

1) 강남모바일 단가표(구글 시트)에서 아이폰 프로/프로맥스 매입 단가를 읽는다
2) 번개장터에서 아이폰 11~17 프로/프로맥스 매물을 최신순으로 모은다
3) 제목+설명으로 모델, 용량, 상태(정상/액파/뒷판/화면불량/고장), 배터리, 사설수리를 판정한다
4) 총 구매비용(판매가+배송비+수수료)이 매입 단가보다 낮은 매물만 골라 HTML 보고서로 만든다
   "단가 대비 절약" = 매입 단가 - 총 구매비용  (이익이 아니라, 단가보다 얼마나 싸게 사는지)

실행:  python3 scan.py                (기본: 최근 3일, 단가보다 1만원 이상 싸게)
       python3 scan.py --days 1 --min-margin 50000
"""
import argparse, csv, datetime as dt, html, io, json, os, re, sys, time
import urllib.parse, urllib.request, zipfile
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))


def _sheet_id():
    """단가표 시트 ID: 클라우드는 비밀값 SHEET_ID, Mac은 sheet_id.txt (둘 다 공개 저장소에 안 올라감)"""
    v = os.environ.get("SHEET_ID", "").strip()
    if not v:
        try:
            with open(os.path.join(HERE, "sheet_id.txt"), encoding="utf-8") as f:
                v = f.read().strip()
        except OSError:
            pass
    return v


SHEET_ID = _sheet_id()
OUT = os.path.join(HERE, "out")
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"}

# ---------------------------------------------------------------- 설정값
SEND_COST = 0             # 산 폰을 친구에게 보내는 택배비 등 추가 비용 (있으면 넣기)
BUYER_FEE = 0.035         # 번개장터 구매 수수료(안전결제). 실제 요율 확인해서 고칠 것
# 배터리 등급 기준 (단가표 공지)
BATT = {"new": (93, 88), "old": (91, 86)}   # 16시리즈 이상 / 15시리즈 이하 : (A, B+)

# 내장 단가표 (단위 만원). 시트를 못 읽거나 시트 날짜가 이것보다 오래됐으면 이걸 쓴다
FALLBACK_DATE = "2026년 12월 22일"
FALLBACK = {
    "17PM": {"caps": {"256G": (130, 124, 118), "512G": (143, 136, 124), "1T": (160, 152, 129)}, "ded": (6, 3, 40)},
    "17PRO": {"caps": {"256G": (118, 109, 91), "512G": (131, 124, 100), "1T": (145, 136, 110)}, "ded": (6, 3, 35)},
    "16PM": {"caps": {"256G": (94, 82, 74), "512G": (106, 94, 82), "1T": (112, 100, 84)}, "ded": (4, 3, 28)},
    "16PRO": {"caps": {"128G": (78, 68, 55), "256G": (85, 75, 61), "512G": (92, 82, 63)}, "ded": (4, 3, 20)},
    "15PM": {"caps": {"256G": (90, 75, 67), "512G": (95, 81, 74), "1T": (98, 83, 75)}, "ded": (4, 2, 32)},
    "15PRO": {"caps": {"128G": (73, 59, 52), "256G": (80, 66, 56), "512G": (84, 70, 58)}, "ded": (4, 2, 26)},
    "14PM": {"caps": {"128G": (68, 60, 52), "256G": (73, 65, 57), "512G": (77, 69, 58)}, "ded": (4, 2, 25)},
    "14PRO": {"caps": {"128G": (59, 49, 41), "256G": (65, 55, 45), "512G": (68, 58, 46)}, "ded": (4, 2, 20)},
    "13PM": {"caps": {"128G": (53, 47, 37), "256G": (58, 52, 41), "512G": (60, 54, 42)}, "ded": (4, 1, 22)},
    "13PRO": {"caps": {"128G": (44, 38, 33), "256G": (50, 44, 36), "512G": (51, 45, 37)}, "ded": (4, 1, 18)},
    "12PM": {"caps": {"128G": (45, 40, 32), "256G": (49, 44, 35), "512G": (51, 46, 36)}, "ded": (3, 1, 16)},
    "12PRO": {"caps": {"128G": (35, 30, 22), "256G": (38, 33, 24), "512G": (39, 34, 25)}, "ded": (2, 1, 12)},
    "11PM": {"caps": {"64G": (30, 25, 17), "256G": (33, 28, 19), "512G": (34, 29, 20)}, "ded": (2, 1, 10)},
    "11PRO": {"caps": {"64G": (23, 18, 15), "256G": (26, 21, 17), "512G": (27, 22, 18)}, "ded": (2, 1, 7)},
}
FALLBACK_PRIVATE = {11: 5, 12: 8, 13: 10, 14: 12, 15: 14, 16: 25, 17: 30}  # 사설수리 문구 차감(만원)
CAP_ORDER = ["64G", "128G", "256G", "512G", "1T"]
GENUINE = {11: 2, 12: 2, 13: 3, 14: 3, 15: 3, 16: 5, 17: 12}   # 정품 수리 문구 1개 차감(만원)


# ---------------------------------------------------------------- 단가표 읽기
def _col(ref):
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n - 1


def read_xlsx_rows(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
            shared.append("".join(t.text or "" for t in si.iter("{%s}t" % ns["m"])))
    sheet = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
    rows = []
    for r in sheet.iter("{%s}row" % ns["m"]):
        row = {}
        for c in r.findall("m:c", ns):
            v = c.find("m:v", ns)
            t = c.get("t")
            if t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter("{%s}t" % ns["m"]))
            elif v is None:
                continue
            elif t == "s":
                val = shared[int(v.text)]
            else:
                val = v.text
            row[_col(c.get("r"))] = val.strip() if isinstance(val, str) else val
        rows.append(row)
    return rows


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def parse_prices(rows):
    prices, private, date = {}, {}, ""
    for start in (5, 11):                       # 시트의 아이폰 표 두 덩어리 (F~K, L~Q)
        cur = None
        for row in rows:
            name = str(row.get(start, "") or "").upper().replace(" ", "")
            cap = str(row.get(start + 1, "") or "").upper().replace(" ", "")
            if re.fullmatch(r"1[1-7](PM|PRO)", name):
                cur = name
                prices[cur] = {"caps": {}, "ded": None}
                d = str(row.get(start + 5, "") or "")
                a = re.search(r"액파\s*-\s*(\d+)", d)
                b = re.search(r"뒷판\s*-\s*(\d+)", d)
                l = re.search(r"LCD\s*-\s*(\d+)", d)
                if a and b and l:
                    prices[cur]["ded"] = (int(a.group(1)), int(b.group(1)), int(l.group(1)))
            elif name and name not in ("모델",):
                cur = None if re.fullmatch(r"[0-9A-Z+]+", name) else cur
            if cur and re.fullmatch(r"(64|128|256|512)G|1T", cap):
                abu = [_num(row.get(start + i)) for i in (2, 3, 4)]
                if all(x is not None for x in abu):
                    prices[cur]["caps"][cap] = tuple(abu)
    for row in rows:
        for v in row.values():
            s = str(v)
            if "사설" in s or re.search(r"iP\d\d\s*=\s*\d+만", s):
                for m in re.finditer(r"iP(\d\d)\s*=\s*(\d+)\s*만", s):
                    private[int(m.group(1))] = int(m.group(2))
            m = re.search(r"20\d\d년\s*\d+월\s*\d+일", s)
            if m and not date:
                date = m.group(0)
    prices = {k: v for k, v in prices.items() if v["caps"] and v["ded"]}
    return prices, private, date


def _ymd(s):
    m = re.search(r"(20\d\d)년\s*(\d+)월\s*(\d+)일", s or "")
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)


def load_prices():
    url = f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/export?format=xlsx"
    try:
        data = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30).read()
        prices, private, date = parse_prices(read_xlsx_rows(data))
        if _ymd(date) < _ymd(FALLBACK_DATE):
            return FALLBACK, FALLBACK_PRIVATE, FALLBACK_DATE, "내장"      # 사진으로 받은 단가표가 시트보다 최신
        if len(prices) >= 10:
            for k, v in FALLBACK_PRIVATE.items():
                private.setdefault(k, v)
            return prices, private, date or "날짜 못 읽음", "시트"
        print(f"! 시트에서 아이폰 프로 단가를 {len(prices)}개만 읽어서 내장 단가표를 씁니다")
    except Exception as e:
        print("! 단가표 다운로드 실패, 내장 단가표 사용:", e)
    return FALLBACK, FALLBACK_PRIVATE, FALLBACK_DATE, "내장"


# ---------------------------------------------------------------- 번개장터
BJ = {"ok": 0, "fail": 0}     # 이번 실행에서 번개장터 요청 성공/실패 수


def bj_get(url, params=None):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    for i in range(3):
        try:
            d = json.load(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20))
            BJ["ok"] += 1
            return d
        except Exception as e:
            if i == 2:
                BJ["fail"] += 1
                print("  ! 요청 실패:", e)
                return None
            time.sleep(2 * (i + 1))


def search(q, pages, since):
    out, cur = [], None
    for _ in range(pages):
        p = {"q": q, "sort": "latest", "size": 60, "policyKey": "pw.product.keyword"}
        if cur:
            p["cursor"] = cur
        d = bj_get("https://api.bunjang.co.kr/api/search/v8/web/search", p)
        time.sleep(0.6)
        if not d:
            break
        sr = (d.get("data", {}).get("responses", {}).get("mainGrid") or {}).get("searchResponse") or {}
        items = [x for x in sr.get("data", []) if x.get("pid") and x.get("type") == "PRODUCT"]
        out += items
        cur = sr.get("cursor")
        if not cur or not items:
            break
        last = parse_time(items[-1].get("updatedAt"))
        if last and last < since:
            break
    return out


def detail(pid):
    d = bj_get(f"https://api.bunjang.co.kr/api/pms/v1/products/{pid}/detail/web")
    time.sleep(0.4)
    try:
        return d["data"]["product"], d["data"].get("shop") or d["data"]["product"].get("shop") or {}
    except Exception:
        return None, {}


def parse_time(s):
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


# ---------------------------------------------------------------- 판정
SKIP_TITLE = re.compile(r"매입|삽니다|사요|구해요|구합니다|구매합니다|구매원|교환|케이스|필름|강화유리|충전기|"
                        r"거치대|스트랩|박스만|공박스|액정만|부품판매|카메라만|기판만|보드만|하우징만|후면만|목업|모형|"
                        r"대여|렌탈|렌트|선착순|한정\s*판매|재고\s*정리|\d{2}\s*/\s*\d{2}\s*/|\[\s*\d{2}\s*,\s*\d{2}|"
                        r"판\s*/\s*교|판교|대교|개인\s*결제|결제\s*창|결제용|케잇|커버|범퍼|그립톡|파우치|스킨|"
                        r"렌즈\s*(보호|커버)|카메라\s*보호")
NONPRO_RE = re.compile(r"(?:아이폰|iphone)\s*(1[1-7])(?!\d)(?!\s*(?:프로|pro|pm|프맥|p\b))")
MODEL_RE = re.compile(r"(?<![0-9])(1[1-7])(프로맥스|프로max|promax|프맥|pm|프로|pro)(?![a-z])")
RISK = ["분실", "도난", "유심락", "심락", "사용제한", "아이클라우드", "icloud", "활성화잠금", "활성화 잠금",
        "액티베이션", "임대폰", "미납", "할부금", "정지폰"]
ABROAD = re.compile(r"해외판|중국판|홍콩판|북미판|미국판|일본판|esim\s*전용")
RISK_OK = re.compile(r"^[^\n]{0,24}?(조회|취급\s*(하지\s*)?않|취급\s*안|매입\s*(도\s*)?가능|전부\s*(다\s*)?가능|해제|아님|아닙|없|"
                     r"정상|x(?![a-z])|무관|안\s*걸|확인\s*완료|이상\s*무)", re.I)
NEG = re.compile(r"^[^\n.!]{0,8}?(아님|아닙|아니|없|해제|정상|x(?![a-z])|무관|안\s*걸|안걸)", re.I)
NEG_C = re.compile(r"^[^\n.!]{0,13}?(없|아님|아닙|아니에|아니고|아니라|무사고|0회|zero)|^\s{0,2}x(?![a-z])", re.I)
OUTSIDE = re.compile(r"외|말고|빼고|제외|나머지|다른|그\s*밖|(?<![a-z])[xo](?![a-z])")      # "전원불량 외 문제 없음" → 전원불량은 맞음
NEG_FAR = re.compile(r"^[^\n.!]{0,20}?(이력|경력|흔적|내역)[^\n.!]{0,8}?(없|x(?![a-z]))|"
                     r"^[^\n.!]{0,12}?(취급\s*(하지|안|x)|안\s*받|매입\s*(안|불가)|받지\s*않)", re.I)
CHECKUP = re.compile(r"(점검|검사|진단)\s*(하여|해서|후|시)")
DONE = re.compile(r"\d\s*회|했|햇|받았|맡겼")       # "사설액정수리 1회, ...(이력x)" 처럼 실제로 한 경우   # "애플은 점검하여 메인보드 결함…" 같은 설명문
# 카메라 하자(렌즈 깨짐, 카메라 멍, 전면카메라 검은 화면)는 화면(LCD)·액파가 아니라 기능 불량
CAM = re.compile(r"(카메라|렌즈|랜즈|망원|광각|접사)[^\n.]{0,15}?(멍|흐림|흐릿|뿌옇|검은\s*화면|깨(?!끗)|파손|금\s*(감|갔|이)|크랙|"
                 r"안\s*됨|안\s*되|안\s*돼|불량|고장|초점|인식\s*(이\s*)?(안|되지|불)|작동\s*(이\s*)?(안|되지|불)|먹통)")
CAM_OK = re.compile(r"^[^\n.!]{0,10}?(안\s*보|안\s*생|수리\s*(완료|했|함|받)|교체\s*(완료|했|함|받))")
AFFIRM = re.compile(r"있|존재|보임|보이|생겼|생김|남아|(?<![a-z])o(?![a-z])")
COND = re.compile(r"^[^\n.!]{0,10}?(되면|발견되|일\s*경우|할\s*경우|시에는|하면\s|지면|질\s*경우)")   # 가정·설명문
LISTED = re.compile(r"^[^\n.!]{0,28}?[,/·및등][^\n.!]{0,22}?(없|x(?![a-z]))")   # "잔상, 멍, 기능하자 일절 없음"
DEAD = re.compile(r"전원\s*(불량|안\s*켜|안\s*들어|x|안됨|불가)|침수|벽돌|부팅\s*(불가|안)|무한\s*사과|무한부팅|"
                  r"메인\s*보드|보드\s*불량|충전\s*(불량|안\s*됨|x)|작업폰|하우징\s*교체|"
                  r"sim\s*없음|유심\s*인식|심\s*인식|통화\s*(불가|안)|데이터\s*연결이?\s*안|베이스\s*밴드|"
                  r"와이파이\s*(에서만|환경에서만)|wi-?fi\s*only|서비스\s*없음|무서비스")
FUNC = re.compile(r"(페이스\s*아이디|페이스id|face\s*id|페아|트루\s*뎁스|카메라|와이파이|wifi|블루투스|나침반|녹음|"
                  r"스피커|마이크|진동|버튼|근접\s*센서|센서|플래시|후레쉬|플래쉬)\s*\S{0,4}\s*(불량|안\s*됨|안\s*돼|안됌|"
                  r"안\s*되|x(?![a-z])|고장|먹통|인식\s*안|작동\s*안|미작동|흔들)")
WEAR = re.compile(r"기스\s*(많|심)|찍힘\s*(많|심|있)|외관\s*(나쁨|안\s*좋|심)|도색\s*(벗|까)|모서리\s*(깨|까)|휘어|휨|"
                  r"외관\s*하")
LCD = re.compile(r"(화면|액정|디스플레이)이?\s*[^\n.]{0,8}?안\s*(나|보|켜|뜨)|액정\s*고장|화면\s*고장|고스트\s*터치|액정\s*나가|화면\s*나가|(액정|화면|디스플레이)\s*[^\n.]{0,10}?(점|줄|선|멍)\s*(\d+\s*(개|군데|곳|줄)|이|하나|한\s*개|있|생|그)|줄\\s*(하나|한\\s*줄|그어|그여|생겼)|화면\s*(불량|먹통|x|꺼짐|하자|선(?!명)|줄)|줄\s*감|초록\s*줄|녹\s*줄|가로\s*줄|세로\s*줄|"
                 r"lcd\s*(점|멍|줄|선|닷|기스|불량|파손|나감|특가|하자|이상)|먹통|터치\s*(가|도|는|이)?\s*(잘\s*)?(불량|안|x|튐|먹|씹)|번인|잔상|백화|불량\s*화소|(죽은|데드|불량|미세한?|작은)\s*픽셀|데드\s*픽셀|픽셀\s*(하나|한\s*(개|군데|곳)|깨|죽|나[갔감]|불량)|액정\s*(불량|나감|멍|하자|이상)|"
                 r"멍\s*(듬|있|이|생|자국|존재|현상)|흑점|백점|화이트\s*닷|빛\s*샘|(검은|검정|까만|블랙|화이트|흰|하얀|녹색|초록|보라|파란|빨간|분홍|핑크)색?\s*(멍|점(?![가-힣])|점\s*(이|있|들|하나|처럼)|닷|줄|선(?!명)|스크린|화면)|"
                 r"(흑|백|녹|황|먹)멍|멍(?=\s*([,.)/!\n]|$))|멍\s*(조금|약간|살짝|크게|작게|하나|자리|한\s*(곳|군데|개))|"
                 r"(액정|화면|디스플레이)[^\n.]{0,12}?(검은|검정|까만)\s*(자국|얼룩|반점)|"
                 r"블랙\s*닷|black\s*dot|안쪽\s*액정|내부\s*액정|속\s*액정|인\s*액정|잉크\s*(번|퍼|샘)|디스플레이\s*(하자|불량|이상)")
FRONT = re.compile(r"액정\s*(파손|깨(?!끗)|금|크랙|박살)|액파|금\s*(감|갔|이\s*가)|깨(?!끗)\s*(짐|졌|진)|크랙|파손|(?<![가-힣])금\s*있")
FRONT_SURE = re.compile(r"(액정|앞\s*면|전면|화면|앞\s*판|앞\s*유리|디스플레이)\s*[^\n.]{0,6}?(파손|깨(?!끗)|(?<![가-힣])금\s*(감|갔|이)|크랙|박살|작살)|액파|"
                        r"(액정|화면|전면|앞\s*면)[^\n.]{0,30}?(위쪽|아래쪽|상단|하단|모서리|구석)[에이]?\s*(작은\s*|미세\s*)?(?<![가-힣])금\s*있")
# 액정(앞 유리)에 기스만 있어도 액파 (친구 기준). 보호필름·강화유리 기스, 테두리 기스는 제외
SCRATCH = re.compile(r"(액정|화면|디스플레이|전면\s*유리|앞\s*유리|앞\s*면|전면)\s*[^\n.,]{0,8}?(잔\s*기스|실\s*기스|칼\s*기스|기스|스크래치|흠집|긁힘|긁힌)|"
                     r"(액정|화면)[^\n.]{0,20}?(없으며|없고|없는데|없지만|없으나)[\s,]*(미세한?|약한|작은|잔|실|생활)\s*(기스|스크래치|흠집)|"
                     r"(액정|화면)에\s+(잔\s*|미세\s*|생활\s*)?(기스|스크래치)[가도는]?\s*[^\n.]{0,6}?(있|많)|"
                     r"(액정|화면)\s*:[^\n.]{0,60}?(기스|스크래치)[가도는]?\s*(조금\s*|약간\s*)?(있|많)")
NOT_GLASS = re.compile(r"필름|강화|보호|케이스|테두리|프레임|측면|모서리|옆면|카메라|무\s*(기스|흠집|스크래치)|노\s*기스")
FILM_AFTER = re.compile(r"^[^\n.]{0,12}?필름\s*(기스|스크래치|에|이에요|입니다|이고)")    # "화면 기스는 필름 기스입니다"
BACK = re.compile(r"(뒷\s*판|뒷\s*면|후\s*면|뒤\s*판|뒷\s*유리|백\s*글라스)[^\n.,]{0,6}?(파손|깨(?!끗)|(?<![가-힣])금|크랙|박살|작살)|"
                  r"(뒷\s*판|뒷\s*면|후\s*면|뒤\s*판)[^\n.]{0,15}?(?<![가-힣])금\s*(있|갔|이\s*가)")
PRIVATE = re.compile(r"사설|비정품|알\s*수\s*없|자가\s*수리|자가\s*교체|수리\s*마저|추출|문구\s*(뜸|떠|있|나)|"
                     r"수리\s*이력\s*(있|o)|액정\s*(한\s*번\s*)?간\s*적|액정\s*(교체|수리)\s*(이력|한\s*적|했)|수리\s*경력\s*(있|o)|수리\s*했|교체\s*(했|함|됨|됌|이력|후)|부품\s*메시지|부품\s*메세지|"
                     r"oled\s*액정|호환\s*액정|액정\s*(교체|갈이|올갈이)|올갈이|재생\s*액정|복원")
REPAIR = re.compile(r"정품\s*(수리|교체)|공식\s*(센터|수리|교체)|애플[^\n.]{0,12}?(수리|교체)|애플\s*스토어|"
                    r"(서비스|애플)\s*센터|리퍼")
CLEAN = re.compile(r"s급|a급|무\s*기스|기스\s*(없|x)|흠집\s*(없|x)|깨끗|생활\s*기스\s*(없|x)")
DING = re.compile(r"찍힘|찍혀|찍힌|기스|흠집|스크래치|까짐|까진|긁힘")
BATT_RE = re.compile(r"(?:배터리|베터리|밧데리|배터리\s*효율|효율|성능|최대\s*용량|배효|배터|베터|battery)\D{0,8}?(\d{2,3})\s*%?", re.I)


POLICY = re.compile(r"a\s*/\s*s|as는|as\s*불가|에이에스|환불|반품|보증|교환|책임|불가해|불가합|단순\s*변심|"
                    r"주의\s*사항|유의\s*사항|과실|소모품|검수\s*기준|등급\s*기준|안내\s*사항|매입\s*안내", re.I)
BAD_DESC = re.compile(r"개인\s*결제|결제\s*창|결제용|재고\s*정리|\d+\s*대\s*한정")


# '교환'이 있어도 환불 안내가 아니라 수리 얘기인 줄은 남긴다 ("액정 사설 교환되어…", "사설업체 배터리 교환")
KEEP_LINE = re.compile(r"사설[^\n]{0,15}?(교환|교체|수리)|알\s*수\s*없|(액정|배터리|베터리|밧데리|카메라)\s*(을|를)?\s*(교환|교체)\s*(한|했|하였|하여|해서|됨|되어)")
GOOD_WORD = re.compile(r"무\s?잔상|미\s?파손|무\s?파손|무\s?멍|노\s?잔상")     # 멀쩡하다는 말을 하자로 읽지 않게


def cond_text(title, desc):
    """판매 업체의 A/S·환불 안내 줄은 빼고 상태 판정용 글을 만든다"""
    keep = [ln for ln in (desc or "").splitlines() if not POLICY.search(ln) or KEEP_LINE.search(ln)]
    t = (title + "\n" + "\n".join(keep)).lower()
    t = re.sub(r"카\s?멍", "카메라 멍", t)
    t = re.sub(r"사설([^\n]{0,15}?(?:교환|교체|수리)\s*(?:되어|하여|해서|한|했|됨|된)[^\n]{0,15}?)알\s*수\s*없", r"사설\1미확인", t)   # '알수없음'의 '없'을 부정으로 읽지 않게
    t = re.sub(r"새\s*액정(?!\s*(보호|필름|강화))", "액정교체함", t)
    return GOOD_WORD.sub(" ", t)


def negated(text, m, far=False, win=13, lists=True):
    after = text[m.end():m.end() + 50]
    n = NEG_C.match(after)
    if n and n.lastindex and n.start(1) > win:
        n = None
    if n:
        gap = after[:n.start(1) if n.lastindex else 0]
        if not OUTSIDE.search(gap) and not AFFIRM.search(gap):
            return True
    l = LISTED.match(after) if lists else None
    if l and not OUTSIDE.search(after[:l.start(1)]) and not AFFIRM.search(after[:l.start(1)]):
        return True
    if COND.match(after):
        return True
    if CHECKUP.search(text[max(0, m.start() - 40):m.start()]):
        return True
    f = NEG_FAR.match(after) if far else None
    if f and not DONE.search(after[:f.end()]) and not AFFIRM.search(after[:f.end()]):
        return True
    return False


def hit(rx, text, far=False, win=13, lists=True):
    """정규식이 맞은 곳 중 '없음/x/아님' 같은 부정이 바로 뒤에 붙지 않은 곳이 있으면 True.
    far=True 면 '침수 이력 전혀 없음', '침수 취급하지 않습니다' 처럼 조금 떨어진 부정도 본다"""
    return any(not negated(text, m, far, win, lists) for m in rx.finditer(text))


def norm(s):
    return re.sub(r"[\s\-_·.,/()\[\]]+", "", (s or "").lower())


def find_model(title):
    t = norm(title).replace("아이폰", "").replace("iphone", "")
    ms = {(m.group(1), "PM" if m.group(2) in ("프로맥스", "프로max", "promax", "프맥", "pm") else "PRO")
          for m in MODEL_RE.finditer(t)}
    if len(ms) != 1:
        return None
    n, k = ms.pop()
    return n + k


def find_cap(title, desc):
    t = (title or "").lower()
    m = re.search(r"(?<!\d)1\s*(?:t|tb|테라)(?![a-z])", t) or re.search(r"(?<!\d)(64|128|256|512)(?!\d)", t)
    if not m:
        d = (desc or "").lower()
        m = re.search(r"(?<!\d)1\s*(?:tb|테라)(?![a-z])", d) or re.search(r"(?<!\d)(64|128|256|512)\s*(?:g|gb|기가)", d)
    if not m:
        return None
    return "1T" if m.group(0).strip().startswith("1") and not m.group(0).strip().startswith("12") else m.group(1) + "G"


def has_risk(text):
    for w in RISK:
        for m in re.finditer(re.escape(w), text, re.I):
            if not RISK_OK.match(text[m.end():m.end() + 30]):
                return w
    return None


def find_batt(text):
    vals = [int(m.group(1)) for m in BATT_RE.finditer(text) if 60 <= int(m.group(1)) <= 100]
    return vals[0] if vals else None


def judge(item, prod, prices, private):
    """상태를 반영한 매입 단가(원, 우리가 살 수 있는 상한)와 판정 내용을 돌려준다"""
    title = item["name"]
    desc = (prod or {}).get("description", "") if prod else ""
    text = f"{title}\n{desc}"
    low = cond_text(title, desc)
    model = find_model(title)
    if not model or model not in prices or NONPRO_RE.search(title.lower()):
        return None
    if prod and str((prod.get("category") or {}).get("id", "600700001")) != "600700001":
        return None                      # 스마트폰 카테고리가 아니면(케이스, 부품 등) 제외
    if BAD_DESC.search(desc):
        return None
    pt = prices[model]
    series = int(model[:2])
    notes, warn = [], []

    cap = find_cap(title, desc)
    if not cap:
        cap = [c for c in CAP_ORDER if c in pt["caps"]][0]
        warn.append("용량 안 적힘(최저 용량으로 계산)")
    elif cap not in pt["caps"]:
        lower = [c for c in CAP_ORDER if c in pt["caps"] and CAP_ORDER.index(c) <= CAP_ORDER.index(cap)]
        alt = lower[-1] if lower else [c for c in CAP_ORDER if c in pt["caps"]][0]
        warn.append(f"단가표에 {cap} 없음({alt}로 계산)")
        cap = alt
    A, B, U = pt["caps"][cap]
    d_front, d_back, d_lcd = pt["ded"]

    risk = has_risk(low)
    if not risk and hit(PRIVATE, low, far=True, win=10, lists=False) and not hit(REPAIR, low):
        risk = "사설수리"                 # 사설수리 이력 있는 폰은 사지 않는다
    if risk:
        return {"model": model, "cap": cap, "state": "위험", "est": None, "notes": [f"'{risk}' 언급"], "warn": warn,
                "batt": None, "A": A, "B": B, "U": U, "skip": f"'{risk}' 언급"}

    batt = find_batt(text)
    if ABROAD.search(low):
        warn.append("해외판: 매입 되는지 친구에게 확인")
    a_cut, b_cut = BATT["new" if series >= 16 else "old"]
    cond = (prod or {}).get("condition", "")

    scratch = any(not negated(low, m) and not NOT_GLASS.search(m.group(0)) and not FILM_AFTER.match(low[m.end():m.end() + 30])
                  for m in SCRATCH.finditer(low))
    cam = any(not negated(low, m) and not CAM_OK.match(low[m.end():m.end() + 20]) for m in CAM.finditer(low))
    body = CAM.sub(lambda m: " " * len(m.group(0)), low)   # 카메라 하자 문구는 지우고(자리는 유지) 화면·외관 판정
    if hit(DEAD, low, far=True):
        state, base = "고장(통)", None
        notes.append("전원/보드/침수 등: 단가 문의")
    elif hit(LCD, body):
        state, base = "화면불량", U - d_lcd
        notes.append(f"중고 {U} - LCD {d_lcd}")
        back = hit(BACK, body)
        # 화면불량에 액정 깨짐·기스도 있으면 액파까지 뺀다 (사용자 기준 2026-12-30)
        if scratch or (hit(FRONT_SURE, BACK.sub(" ", body)) if back else hit(FRONT, body)):
            state, base = "화면불량+액파", base - d_front
            notes.append(f"액정 파손도 있음: - 액파 {d_front}")
        if back:
            state, base = state + "+뒷판", base - d_back
            notes.append(f"뒷판 파손도 있음: - 뒷판 {d_back}")
        if cam:
            warn.append("카메라 하자도 있음: 추가 차감 친구에게 확인")
    elif hit(FRONT, body) or hit(BACK, body) or scratch:
        back = hit(BACK, body)
        rest = BACK.sub(" ", body)
        crack = hit(FRONT_SURE, rest) if back else hit(FRONT, rest)
        front = crack or scratch
        if front and back:
            state, base = "액파+뒷판", U - d_front - d_back
            notes.append(f"중고 {U} - 액파 {d_front} - 뒷판 {d_back}")
        elif back:
            state, base = "뒷판파손", U - d_front
            notes.append(f"중고 {U} - 액파 {d_front} (뒷판=액파)")
        elif crack:
            state, base = "액파", U - d_front
            notes.append(f"중고 {U} - 액파 {d_front}")
        else:
            state, base = "액파(액정 기스)", U - d_front
            notes.append(f"액정 기스도 액파: 중고 {U} - 액파 {d_front}")
        warn.append("화면 정상인지 사진 확인")
        if cam:
            warn.append("카메라 하자도 있음: 추가 차감 친구에게 확인")
    elif cam:
        state, base = "기능불량", U - d_front
        notes.append(f"카메라 하자(시트: 액파 단가 시작): 중고 {U} - 액파 {d_front}")
        warn.append("카메라 추가 차감은 친구에게 확인")
    elif hit(FUNC, body):
        state, base = "기능불량", U - d_front
        notes.append(f"기능 불량(시트: 액파 단가 시작): 중고 {U} - 액파 {d_front}")
        warn.append("Face ID·카메라 등 추가 차감은 친구에게 확인")
    elif hit(WEAR, body):
        state, base = "외관 심함", U - d_front
        notes.append(f"외관 찍힘·기스 심함(시트: 액파 매입): 중고 {U} - 액파 {d_front}")
    elif cond == "DAMAGED":
        state, base = "파손(종류 불명)", U - d_lcd
        notes.append(f"판매자가 '고장/파손' 선택. 화면불량 기준으로 보수적 계산: 중고 {U} - LCD {d_lcd}")
        warn.append("어디가 고장인지 물어볼 것")
    else:
        # 모든 매입 단가는 '중고' 가격이 기준 (A/B+는 실물 보고 친구가 판단하는 것이라 계산에 안 넣음)
        state, base = "정상", U
        notes.append(f"중고 {U:g} 기준")
        if batt and batt >= b_cut and not hit(DING, low):
            warn.append(f"참고: 외관 깨끗하면 B+ {B:g} / A {A:g} 가능 (친구 판단)")

    if base is not None:
        if batt is not None and batt <= 80:
            base -= d_front
            notes.append(f"배터리 {batt}% (80% 이하): 액파 {d_front} 추가 차감")
        if hit(PRIVATE, low, far=True, win=10, lists=False):
            base -= private.get(series, 0)
            notes.append(f"사설수리 언급: -{private.get(series, 0)}")
        elif hit(REPAIR, low):
            base -= GENUINE.get(series, 3)
            notes.append(f"정품 수리 문구 1개 가정: -{GENUINE.get(series, 3)}")
            warn.append("정품 수리 문구 개수 확인(2개 이상이면 더 차감)")
    if batt is None:
        warn.append("배터리 % 안 적힘")
    return {"model": model, "cap": cap, "state": state, "est": None if base is None else int(base * 10000),
            "notes": notes, "warn": warn, "batt": batt, "A": A, "B": B, "U": U, "skip": None}


# ---------------------------------------------------------------- 보고서
LABEL = {"PM": "프로맥스", "PRO": "프로"}


def mname(m):
    return f"{m[:2]} {LABEL[m[2:]]}"


def won(x):
    return "-" if x is None else f"{x:,}원"


def write_report(rows, prices, private, date, src, args, stats, path):
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    good = [r for r in rows if r["margin"] is not None and r["margin"] >= args.min_margin and not r["j"]["bait"]]
    bait = [r for r in rows if r["j"]["bait"]]
    nego = [r for r in rows if r["margin"] is not None and not r["j"]["bait"]
            and args.min_margin - args.nego <= r["margin"] < args.min_margin]
    ask = [r for r in rows if r["j"]["state"] == "고장(통)" and not r["j"]["bait"]]
    def card(r):
        j, it, pr = r["j"], r["item"], r["prod"] or {}
        img = it.get("productImage", "").replace("{res}", "300")
        url = f"https://m.bunjang.co.kr/products/{it['pid']}"
        ship = r["ship"]
        tags = "".join(f'<span class="w">{html.escape(w)}</span>' for w in j["warn"])
        m = r["margin"]
        need = args.min_margin - m if m is not None and m < args.min_margin else 0
        mcls = "good" if m is not None and m >= args.min_margin else "bad"
        return f"""<a class="card" href="{url}" target="_blank" rel="noopener">
<img src="{img}" loading="lazy" alt="">
<div class="body">
 <div class="top"><b>{mname(j['model'])} {j['cap']}</b> <span class="st st-{html.escape(j['state'][:2])}">{html.escape(j['state'])}</span>
 {f'<span class="bt">배터리 {j["batt"]}%</span>' if j['batt'] else ''}</div>
 <div class="ttl">{html.escape(it['name'])}</div>
 <div class="nums"><span>판매가 <b>{won(it['price'])}</b>{' + 배송 ' + won(ship) if ship else ''}</span>
 <span>매입 단가 <b>{won(j['est'])}</b></span>
 <span class="{mcls}">단가 대비 <b>{won(m)}</b> 싸게</span>{f'<span class="bad">{need:,}원 깎아야 함</span>' if need and not j.get('bait') and m is not None else ''}</div>
 <div class="calc">{html.escape(' · '.join(j['notes']))}</div>
 <div>{tags}</div>
 <div class="meta">{html.escape(r['ago'])} · {html.escape(pr.get('geoLabel') or '')} · 판매자 후기 {r['reviews']}개</div>
</div></a>"""
    ptable = "".join(
        f"<tr><td>{mname(k)}</td><td>{c}</td><td>{a:g}</td><td>{b:g}</td><td>{u:g}</td>"
        f"<td>{u - v['ded'][0]:g}</td><td>{u - v['ded'][2]:g}</td></tr>"
        for k, v in sorted(prices.items(), key=lambda kv: (-int(kv[0][:2]), kv[0][2:] != "PM"))
        for c, (a, b, u) in sorted(v["caps"].items(), key=lambda kv: CAP_ORDER.index(kv[0])))
    doc = f"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>아이폰 프로 매입 후보 {now}</title>
<style>
body{{font-family:-apple-system,'Apple SD Gothic Neo',sans-serif;margin:0;background:#f4f4f6;color:#111}}
header{{background:#111;color:#fff;padding:16px 20px}} header h1{{margin:0;font-size:20px}} header p{{margin:4px 0 0;color:#bbb;font-size:13px}}
main{{max-width:1100px;margin:0 auto;padding:16px}} h2{{font-size:17px;margin:24px 0 8px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:12px}}
.card{{display:flex;gap:10px;background:#fff;border-radius:12px;padding:10px;color:inherit;text-decoration:none;box-shadow:0 1px 3px #0001}}
.card:hover{{box-shadow:0 2px 10px #0002}} .card img{{width:96px;height:96px;object-fit:cover;border-radius:8px;flex:none;background:#eee}}
.body{{min-width:0;font-size:13px;line-height:1.45}} .top{{font-size:15px}} .ttl{{color:#555;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.nums{{display:flex;flex-wrap:wrap;gap:0 10px}} .good b{{color:#0a8f3c}} .bad b{{color:#c62828}}
.calc{{color:#777;font-size:12px}} .meta{{color:#999;font-size:12px}}
.st{{font-size:12px;padding:1px 6px;border-radius:6px;background:#e3f2fd;color:#0d47a1}} .st-액파,.st-뒷판{{background:#fff3e0;color:#e65100}}
.st-화면,.st-파손{{background:#fce4ec;color:#ad1457}} .st-고장{{background:#eee;color:#333}} .bt{{font-size:12px;color:#555}}
.w{{display:inline-block;font-size:11px;background:#fff8e1;color:#8d6e00;border-radius:5px;padding:0 5px;margin:2px 3px 0 0}}
table{{border-collapse:collapse;background:#fff;font-size:13px;width:100%}} td,th{{border:1px solid #ddd;padding:4px 8px;text-align:right}} td:first-child,th:first-child{{text-align:left}}
.note{{font-size:13px;color:#555;background:#fff;border-radius:10px;padding:10px 14px}}
</style></head><body>
<header><h1>아이폰 프로 매입 후보 · {now}</h1>
<p>단가표: 강남모바일 {html.escape(date)} ({src}) · 최근 {args.days}일 매물 {stats['seen']}개 확인 · 모델 인식 {stats['matched']}개 · 위험·사설수리로 제외 {stats['risk']}개 · 단가보다 {args.min_margin:,}원 이상 싼 것만</p></header>
<main>
<div class="note"><b>단가표 가격은 우리가 매입하는 가격(살 때 낼 수 있는 상한)이에요. 우리가 파는 가격이 아니에요.</b><br>
단가 대비 = 매입 단가(상태 차감 반영) − 총 구매비용(판매가 + 배송비 + 번개장터 수수료 {BUYER_FEE*100:g}%{f' + 기타 {SEND_COST:,}원' if SEND_COST else ''}). 이익이 아니라 단가보다 얼마나 싸게 사는지예요.
상태는 제목과 설명 글로 자동 판정한 것이라 틀릴 수 있어요. <b>사기 전에 반드시 사진, 배터리 %, 수리 내역(설정 &gt; 일반 &gt; 정보), 분실/사용제한 여부를 판매자에게 확인</b>하세요.</div>
<h2>단가보다 싸게 살 수 있는 매물 {len(good)}개 (많이 싼 순)</h2>
<div class="grid">{''.join(card(r) for r in good) or '<p>조건에 맞는 매물이 없어요.</p>'}</div>
<h2>단가와 비슷한 매물 {len(nego)}개: 단가보다 {args.nego:,}원 이내로 비쌈 (깎으면 됨)</h2>
<div class="grid">{''.join(card(r) for r in nego) or '<p>없음</p>'}</div>
<h2>고장(전원·보드·침수) 매물 {len(ask)}개: 단가표에 없음, 친구에게 매입가 확인 필요</h2>
<div class="grid">{''.join(card(r) for r in ask[:40]) or '<p>없음</p>'}</div>
<h2>너무 싼 매물 {len(bait)}개: 사기·미끼·부품일 가능성 높음 (참고용)</h2>
<div class="grid">{''.join(card(r) for r in bait[:30]) or '<p>없음</p>'}</div>
<h2>이번에 쓴 단가표 (만원)</h2>
<table><tr><th>모델</th><th>용량</th><th>A급</th><th>B+급</th><th>중고</th><th>액파</th><th>화면불량</th></tr>{ptable}</table>
<p class="note">사설수리 문구 차감(만원): {', '.join(f'{k}시리즈 {v}' for k, v in sorted(private.items()))}</p>
</main></body></html>"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(doc)


# ---------------------------------------------------------------- 메인
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=3, help="최근 며칠 안에 올라온(끌올 포함) 매물만")
    ap.add_argument("--min-margin", type=int, default=0, help="매입 단가보다 이 금액 이상 싸게 살 수 있는 매물만 후보로 (0 = 단가 이하)")
    ap.add_argument("--nego", type=int, default=30000, help="단가보다 이만큼까지 비싼 매물은 '단가와 비슷(협상 후보)'으로 따로 보여줌")
    ap.add_argument("--pages", type=int, default=4, help="검색어마다 최대 몇 페이지(60개씩)")
    ap.add_argument("--models", default="11,12,13,14,15,16,17", help="볼 시리즈, 예: 15,16,17")
    args = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)

    prices, private, date, src = load_prices()
    print(f"단가표 {date} ({src}): 아이폰 프로 {len(prices)}개 모델")
    since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=args.days)

    seen = {}
    for n in [int(x) for x in args.models.split(",")]:
        for q, pages in ((f"아이폰{n}프로", args.pages), (f"아이폰{n}프로맥스", args.pages),
                         (f"아이폰{n}프로 파손", 1), (f"아이폰{n}프로 액정", 1), (f"아이폰{n}프로 고장", 1)):
            got = search(q, pages, since)
            new = 0
            for it in got:
                if it["pid"] not in seen:
                    seen[it["pid"]] = it
                    new += 1
            print(f"  {q}: {len(got)}개 (새 매물 {new})")

    stats = {"seen": 0, "matched": 0, "risk": 0}
    rows = []
    cands = []
    for it in seen.values():
        t = parse_time(it.get("updatedAt"))
        if it.get("ad") or it.get("status") != "SELLING" or (t and t < since):
            continue
        stats["seen"] += 1
        if SKIP_TITLE.search(it["name"]) or not it.get("price") or it["price"] < 50000:
            continue
        model = find_model(it["name"])
        if not model or model not in prices:
            continue
        top = max(a for a, b, u in prices[model]["caps"].values()) * 10000
        if it["price"] > top:          # A급 최고가보다 비싸면 볼 필요 없음
            continue
        cands.append(it)
    print(f"상세 확인할 매물 {len(cands)}개 ...")
    for i, it in enumerate(cands, 1):
        prod, shop = detail(it["pid"])
        if prod and prod.get("saleStatus") not in (None, "SELLING"):
            continue
        j = judge(it, prod, prices, private)
        if not j:
            continue
        stats["matched"] += 1
        if j["skip"]:
            stats["risk"] += 1
            continue
        ship = 0
        if prod:
            tr = prod.get("trade") or {}
            if not tr.get("freeShipping"):
                ship = ((tr.get("shippingSpecs") or {}).get("DEFAULT") or {}).get("fee") or 0
        margin = None
        if j["est"] is not None:
            margin = int(j["est"] - it["price"] - ship - it["price"] * BUYER_FEE - SEND_COST)
        j["bait"] = False
        if j["state"].startswith("정상") and it["price"] < j["U"] * 10000 * 0.6:
            j["bait"] = True
        elif j["est"] is not None and it["price"] < j["est"] * 0.3:
            j["bait"] = True
        if j["bait"]:
            j["warn"].insert(0, "시세보다 너무 쌈: 사기/미끼/부품 매물 의심")
        t = parse_time(it.get("updatedAt"))
        hrs = (dt.datetime.now(dt.timezone.utc) - t).total_seconds() / 3600 if t else 0
        ago = f"{int(hrs * 60)}분 전" if hrs < 1 else (f"{int(hrs)}시간 전" if hrs < 48 else f"{int(hrs // 24)}일 전")
        reviews = (shop or {}).get("reviewCount", "?")
        rows.append({"item": it, "prod": prod, "j": j, "ship": ship, "margin": margin, "ago": ago, "reviews": reviews})
        if i % 20 == 0:
            print(f"  {i}/{len(cands)}")

    rows.sort(key=lambda r: -(r["margin"] if r["margin"] is not None else -10**9))
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M")
    path = os.path.join(OUT, f"report-{stamp}.html")
    write_report(rows, prices, private, date, src, args, stats, path)
    with open(os.path.join(OUT, f"list-{stamp}.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["미끼의심", "모델", "용량", "상태", "배터리", "판매가", "배송비", "매입단가", "단가대비절약", "계산", "주의", "올린시간", "링크", "제목", "절약률", "후기수", "설명"])
        for r in rows:
            j = r["j"]
            w.writerow(["의심" if j["bait"] else "", mname(j["model"]), j["cap"], j["state"], j["batt"] or "", r["item"]["price"], r["ship"],
                        j["est"] or "", r["margin"] if r["margin"] is not None else "", " · ".join(j["notes"]),
                        " / ".join(j["warn"]), r["ago"], f"https://m.bunjang.co.kr/products/{r['item']['pid']}",
                        r["item"]["name"],
                        f"{r['margin'] / r['item']['price'] * 100:.1f}%" if r["margin"] is not None else "",
                        r["reviews"], ((r["prod"] or {}).get("description") or "").replace("\n", " / ")[:600]])
    good = [r for r in rows if r["margin"] is not None and r["margin"] >= args.min_margin and not r["j"]["bait"]]
    print(f"\n완료: 후보 {len(good)}개 / 판정 {len(rows)}개\n보고서: {path}")
    for r in good[:15]:
        j = r["j"]
        print(f"  +{r['margin']:>8,}원  {mname(j['model'])} {j['cap']} [{j['state']}] {r['item']['price']:,}원  "
              f"https://m.bunjang.co.kr/products/{r['item']['pid']}")


if __name__ == "__main__":
    main()
