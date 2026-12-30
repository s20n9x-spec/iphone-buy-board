"""
당근 중고거래에서 아이폰 프로 매물을 가져온다 (watch.py 가 2시간에 한 번 부름)

- 당근 웹 검색은 동네를 지정해도 전국이 나와서, 매물에 붙은 위치로 우리 지역 것만 남긴다
- 막히면(403/429) 우회하지 않고 바로 멈추고, 하루 뒤에 한 번만 다시 해 본다
"""
import json, math, re, time, urllib.error, urllib.parse, urllib.request

BASE = "https://www.daangn.com"
UA = {"User-Agent": "iphone-buy-board/1.0", "Accept-Language": "ko-KR"}
WAIT = 4                  # 요청 사이 쉬는 시간(초)
EVERY_H = 2               # 몇 시간마다
BLOCK_H = 24              # 막히면 이 시간 동안 쉼
MAX_PAGES = 25            # 한 번에 확인하는 매물 페이지 최대 수
MIN_PRICE = 50000         # 1천원·5천원 같은 미끼 가격 제외

# 지역: (이름, 위도, 경도, 반경 km). 바꾸려면 여기만 고친다
AREAS = [
    ("역삼", 37.5007, 127.0365, 3.5),
    ("잠실", 37.5110, 127.0860, 3.5),
    ("성남", 37.4050, 127.1190, 8.0),
    ("경기광주", 37.4000, 127.2650, 11.0),
]


LAST = {}                 # 매물을 못 읽었을 때 원인을 보려고 마지막 응답 정보를 남긴다


class Blocked(Exception):
    pass


def get(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25) as r:
            page = r.read().decode("utf-8", "replace")
            t = re.search(r"<title[^>]*>(.*?)</title>", page, re.S)
            LAST.update(status=r.status, path=urllib.parse.urlsplit(r.geturl()).path[:80], size=len(page),
                        title=t.group(1).strip()[:80] if t else "", bot='"isBot":true' in page,
                        filters=(re.search(r'"currentFilters":\{[^}]*\}', page) or [""])[0][:120],
                        cards=page.count("boostedAt"))
            if r.status == 202 or not page:      # 봇 확인에 걸린 응답: 우회하지 않고 멈춘다
                raise Blocked(f"HTTP {r.status} 빈 응답")
            return page
    except Blocked:
        raise
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 429):
            raise Blocked(f"HTTP {e.code}")
        if e.code in (404, 410):
            return ""
        print("  ! 당근 요청 실패:", e.code)
    except Exception as e:
        print("  ! 당근 요청 실패:", e)
    finally:
        time.sleep(WAIT)
    return None


def _objects(page, start):
    dec = json.JSONDecoder()
    for m in re.finditer(start, page):
        try:
            yield dec.raw_decode(page, m.start() + m.group(0).index("{"))[0]
        except ValueError:
            continue


def area_of(coords):
    """매물 위치가 우리 지역이면 지역 이름, 아니면 None (겹치면 중심에 더 가까운 곳)"""
    best = None
    for c in coords or []:
        for name, la, lo, km in AREAS:
            d = math.hypot((c["latitude"] - la) * 111, (c["longitude"] - lo) * 88.2) / km
            if d <= 1 and (best is None or d < best[0]):
                best = (d, name)
    return best and best[1]


def price_of(o):
    try:
        return int(float(o.get("price") or 0))
    except (TypeError, ValueError):
        return 0


def search(q):
    """(전국 매물 수, 우리 지역 매물 목록). 요청 실패면 (None, [])"""
    page = get(f"{BASE}/kr/search/buy-sell/?" + urllib.parse.urlencode({"q": q}))
    if page is None:
        return None, []
    total, out = 0, []
    for o in _objects(page, r'\{"id":"/kr/buy-sell/'):
        if "boostedAt" not in o or "contentCoordinates" not in o:
            continue
        total += 1
        area = area_of(o["contentCoordinates"])
        if not area or not str(o.get("href", "")).startswith("/kr/buy-sell/"):
            continue
        dong = (o.get("region") or {}).get("name") or ""
        out.append({
            "pid": "dg" + str(o["dbId"]), "name": o["title"], "price": price_of(o), "status": o.get("status"),
            "updatedAt": o.get("boostedAt"), "productImage": o.get("thumbnail") or "", "src": "dg",
            "url": BASE + o["href"], "content": o.get("content") or "",
            "geo": f"{dong} ({area})" if dong != area else dong,
        })
    return total, out


def status(url):
    """매물 페이지에서 (상태, 가격). 글이 없어졌으면 ("Gone", None), 확인 못 하면 (None, None)"""
    page = get(url)
    if page is None:
        return None, None
    if not page:
        return "Gone", None
    for o in _objects(page, r'"product":\{"id":"/kr/buy-sell/'):
        if o.get("status"):
            return o["status"], price_of(o)
    return None, None
