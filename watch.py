#!/usr/bin/env python3
"""
아이폰 프로 매입 감시기 (매시간 자동 실행, 결과를 GitHub Pages 사이트로 올림)

※ 단가표 가격 = 우리가 매입하는 가격(살 때 낼 수 있는 상한). 우리가 파는 가격이 아니다.

하는 일
 1) 단가표(구글 시트)를 새로 읽는다
 2) 번개장터 최신 매물 첫 페이지만 본다 (요청을 적게 하려고)
 3) 처음 보는 매물·가격이 바뀐 매물만 상세 글을 읽는다. 후보는 2시간마다 팔렸는지 다시 확인
 3-1) 당근 매물은 Mac 이 2시간마다 모아 올린 karrot.json 에서 가져온다
 4) dashboard.html 과 board.json(같은 데이터만)을 새로 만든다 (단가보다 싼 순)
 5) 단가 이하 새 매물이 생기면 Mac 알림
 6) site/ 저장소가 있으면 index.html 로 복사해서 GitHub Pages 에 올린다 (커밋은 하나만 유지)

지금은 GitHub Actions(.github/workflows/watch.yml)가 클라우드에서 매시간 돌린다. Mac이 꺼져 있어도 됨.
실행:  python3 watch.py            (24시간 매시간)
       python3 watch.py --force    (시간 상관없이 한 번)
       python3 watch.py --seed     (처음 한 번: 최근 3일 치를 여러 페이지 모음)
"""
import argparse, datetime as dt, html, json, os, shutil, subprocess, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scan as S
import karrot as K

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "data", "state.json")
DASH = os.path.join(HERE, "dashboard.html")
BOARD = os.path.join(HERE, "board.json")    # 같은 데이터만 따로 (매입장부 사이트의 매입보드 탭이 읽음)
SITE = os.path.join(HERE, "site")          # GitHub Pages 저장소 (있으면 매번 올림)

DAYS = 7                 # 최근 며칠 안에 올라온(끌올 포함) 매물만 유지
NEAR = 50000             # 단가보다 이만큼까지 비싼 건 '비슷'으로 보여줌
FAR = 150000             # 단가보다 이만큼까지 비싼 건 '흥정 필요'로 보여줌
NOTIFY_MIN = 0           # 단가 대비 이 금액 이상 싸면 알림 (0 = 단가 이하면 알림)
RECHECK_NEAR_H = 0.8     # 단가 이하·5만 이내·단가 문의 매물: 갱신 때마다 팔렸는지 확인
RECHECK_FAR_H = 3        # 흥정 필요(5만~15만 비쌈) 매물: 3시간마다 확인 (요청을 줄이려고)
QUIET = range(0)         # 쉬는 시간 없음 (24시간 매시간 갱신). 쉬게 하려면 예: range(1, 8)
UTC = dt.timezone.utc


def now():
    return dt.datetime.now(UTC)


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"items": {}, "notified": [], "runs": []}


def save_state(st):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False)
    os.replace(tmp, STATE)


def notify(title, msg):
    if not shutil.which("osascript"):          # 클라우드(리눅스)에서는 알림 없음
        return
    esc = lambda s: s.replace("\\", "\\\\").replace('"', '\\"')
    subprocess.run(["osascript", "-e", f'display notification "{esc(msg)}" with title "{esc(title)}" sound name "Glass"'],
                   check=False, capture_output=True)


def discord(new_good, rows, new_rows, removed):
    """단가 이하 새 매물을 디스코드 웹훅으로 보낸다. 주소는 환경변수 DISCORD_WEBHOOK (GitHub 비밀값)"""
    url = os.environ.get("DISCORD_WEBHOOK", "").strip()
    if not url:
        return None
    good = sum(1 for r in rows if r["diff"] is not None and r["diff"] >= 0 and not r["bait"])
    near = sum(1 for r in rows if r["diff"] is not None and -NEAR <= r["diff"] < 0 and not r["bait"])
    head = (f"**단가 이하 새 매물 {len(new_good)}개**\n"
            f"이번 갱신: 새 매물 {new_rows}개 · 팔려서 지움 {removed}개\n"
            f"지금 보드: 단가 이하 {good}개 · 5만 이내 {near}개\n"
            f"<https://s20n9x-spec.github.io/iphone-buy-board/>")
    embeds = []
    for r in new_good[:10]:
        bits = [f"판매 {r['price']:,}원 · 단가 {r['est']:,}원",
                f"**단가보다 {r['diff']:,}원 싸게** ({r['rate']}%)"]
        info = " · ".join(x for x in [r["state"], f"배터리 {r['batt']}%" if r["batt"] else "", r["geo"]] if x)
        if info:
            bits.append(info)
        if r["warn"]:
            bits.append("⚠ " + r["warn"][0])
        em = {"title": f"{r['model']} {r['cap']}"[:250], "url": link(r),
              "description": "\n".join(bits)[:1000], "color": 0x2E9E5B,
              "footer": {"text": (("당근 · " if r["src"] == "dg" else "") + r["title"])[:200]}}
        if r["img"].startswith("https://"):
            em["thumbnail"] = {"url": r["img"]}
        embeds.append(em)
    body = json.dumps({"content": head, "embeds": embeds, "allowed_mentions": {"parse": []}}).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json", "User-Agent": "DiscordBot (iphone-buy-board, 1.0)"})
    try:
        urllib.request.urlopen(req, timeout=20).read()
        return True
    except Exception as e:
        print("! 디스코드 전송 실패:", e)
        return False


def load_photos():
    """사진을 직접 보고 적은 하자 (photos.json). add 는 상태 판정에 더하고 note 는 매물 카드에 보여준다"""
    try:
        with open(os.path.join(HERE, "photos.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


PHOTOS = load_photos()


def link(r):
    return r.get("url") or f"https://m.bunjang.co.kr/products/{r['pid']}"


def evaluate(e, prices, private):
    """저장된 매물 하나를 지금 단가표로 판정. 대시보드에 안 띄울 거면 None"""
    it, prod = e["item"], e.get("prod")
    ph = PHOTOS.get(str(it["pid"])) or {}
    seen = dict(prod or {}, description=((prod or {}).get("description") or "") + "\n" + ph["add"]) if ph.get("add") else prod
    j = S.judge(it, seen, prices, private)
    if not j or j["skip"] or ph.get("hide"):
        return None
    if ph.get("note"):
        j["warn"].insert(0, "사진 확인: " + ph["note"])
    direct = it.get("src") == "dg"        # 당근은 직거래: 배송비·안전결제 수수료 없음
    ship = 0
    if prod and not direct:
        tr = prod.get("trade") or {}
        if not tr.get("freeShipping"):
            ship = ((tr.get("shippingSpecs") or {}).get("DEFAULT") or {}).get("fee") or 0
    price = it["price"]
    cost = int(price + ship + (0 if direct else price * S.BUYER_FEE) + S.SEND_COST)
    diff = None if j["est"] is None else j["est"] - cost
    bait = (j["state"].startswith("정상") and price < j["U"] * 10000 * 0.6) or \
           (j["est"] is not None and price < j["est"] * 0.3)
    return {
        "pid": it["pid"], "src": it.get("src") or "bj", "url": it.get("url") or "", "title": it["name"], "price": price, "ship": ship, "direct": direct, "cost": cost,
        "est": j["est"], "diff": diff, "rate": None if diff is None else round(diff / cost * 100, 1),
        "model": S.mname(j["model"]), "series": int(j["model"][:2]), "cap": j["cap"], "state": j["state"],
        "batt": j["batt"], "notes": j["notes"], "warn": j["warn"], "bait": bait,
        "img": (it.get("productImage") or "").replace("{res}", "300"),
        "geo": (prod or {}).get("geoLabel") or "", "reviews": e.get("reviews"),
        "updated": it.get("updatedAt"), "first_seen": e["first_seen"],
        "desc": ((prod or {}).get("description") or "")[:500],
    }


def collect(st, prices, args):
    since = now() - dt.timedelta(days=DAYS)
    pages = 4 if args.seed else 1
    found, fetched = 0, 0
    for n in [int(x) for x in args.models.split(",")]:
        for q in (f"아이폰{n}프로", f"아이폰{n}프로맥스", f"아이폰{n}프로 파손", f"아이폰{n}프로 액정"):
            for it in S.search(q, pages, since):
                t = S.parse_time(it.get("updatedAt"))
                if it.get("status") and it.get("status") != "SELLING":
                    st["items"].pop(str(it["pid"]), None)      # 검색에 판매완료·예약중으로 나오면 바로 지움
                    continue
                if it.get("ad") or (t and t < since):
                    continue
                if S.SKIP_TITLE.search(it["name"]) or not it.get("price") or it["price"] < 50000:
                    continue
                model = S.find_model(it["name"])
                if not model or model not in prices:
                    continue
                top = max(a for a, b, u in prices[model]["caps"].values()) * 10000
                if it["price"] > top + FAR:
                    continue
                found += 1
                key = str(it["pid"])
                e = st["items"].get(key)
                if e is None or e["item"].get("price") != it["price"] or e.get("prod") is None:
                    prod, shop = S.detail(it["pid"])
                    fetched += 1
                    if prod and prod.get("saleStatus") not in (None, "SELLING"):
                        st["items"].pop(key, None)
                        continue
                    e = {"first_seen": (e or {}).get("first_seen", iso(now())), "prod": prod,
                         "reviews": (shop or {}).get("reviewCount"), "checked": iso(now())}
                    st["items"][key] = e
                e["item"] = it
                e["last_seen"] = iso(now())
    return found, fetched


def collect_karrot(st, prices, private, models, force=False):
    """당근: 2시간마다. 막히면 그 자리에서 멈추고 하루 쉰다"""
    k = st.setdefault("karrot", {})
    age = lambda key: (now() - S.parse_time(k[key])).total_seconds() / 3600 if k.get(key) else 1e9
    if age("blocked") < K.BLOCK_H or (age("tried") < K.EVERY_H - 0.3 and not force):
        return
    k["tried"] = iso(now())
    since = now() - dt.timedelta(days=DAYS)
    total = local = fails = pages = 0
    try:
        for n in models:
            for q in (f"아이폰{n}프로", f"아이폰{n}프로맥스"):
                cnt, items = K.search(q)
                if cnt is None:
                    fails += 1
                    if fails >= 3:
                        raise K.Blocked("요청이 계속 실패")
                    continue
                total += cnt
                for it in items:
                    key, t = it["pid"], S.parse_time(it["updatedAt"])
                    if it["status"] != "Ongoing":
                        st["items"].pop(key, None)
                        continue
                    # 성남 '판교'는 지명이라 '판매/교환' 규칙에서 뺀다
                    if (t and t < since) or it["price"] < K.MIN_PRICE or S.SKIP_TITLE.search(it["name"].replace("판교", "")):
                        continue
                    model = S.find_model(it["name"])
                    if not model or model not in prices:
                        continue
                    if it["price"] > max(a for a, b, u in prices[model]["caps"].values()) * 10000 + FAR:
                        continue
                    local += 1
                    e = st["items"].get(key) or {"first_seen": iso(now()), "reviews": None}
                    e["prod"] = {"description": it["content"], "geoLabel": it["geo"]}
                    e["item"], e["last_seen"], e["checked"] = it, iso(now()), iso(now())
                    st["items"][key] = e
        # 이번 검색에 안 나온 후보만 매물 페이지로 팔렸는지 확인
        for key, e in list(st["items"].items()):
            if not key.startswith("dg") or e.get("checked", "") >= k["tried"]:
                continue
            r = evaluate(e, prices, private)
            if not r or (r["diff"] is not None and r["diff"] < -FAR):
                continue
            if pages >= K.MAX_PAGES:
                break
            pages += 1
            s, price = K.status(e["item"]["url"])
            if s == "Ongoing":
                e["checked"] = iso(now())
                e["item"]["price"] = price or e["item"]["price"]
            elif s:
                st["items"].pop(key, None)
        if total:
            k["at"] = iso(now())
            k.pop("blocked", None)
            k.pop("diag", None)
        else:
            k["diag"] = dict(K.LAST)
            print("! 당근: 매물을 하나도 못 읽음 (페이지 구조가 바뀌었을 수 있음)")
    except K.Blocked as err:
        k["blocked"] = iso(now())
        print(f"! 당근이 막음({err}): 하루 쉬고 다시 해 봄")
    k["found"], k["local"] = total, local
    print(f"당근: 전국 {total}개 중 우리 지역 {local}개, 페이지 확인 {pages}번")


def merge_karrot(st):
    """당근 매물은 Mac(karrot_mac.py)이 모아 올린 karrot.json 에서 가져온다"""
    with open(os.path.join(HERE, "karrot.json"), encoding="utf-8") as f:
        k = json.load(f)
    for key in [x for x in st["items"] if x.startswith("dg")]:
        st["items"].pop(key)
    st["items"].update({a: b for a, b in k["items"].items() if a.startswith("dg")})
    st["karrot"] = k["karrot"]


def recheck(st, prices, private):
    """대시보드에 뜰 매물이 아직 팔리는 중인지 확인. 판매완료·예약중·삭제면 지운다"""
    n, fails = 0, 0
    for key, e in list(st["items"].items()):
        if key.startswith("dg"):         # 당근 매물은 collect_karrot 에서 확인
            continue
        r = evaluate(e, prices, private)
        if not r or (r["diff"] is not None and r["diff"] < -FAR):
            continue
        hours = RECHECK_NEAR_H if (r["diff"] is None or r["diff"] >= -NEAR) else RECHECK_FAR_H
        last = S.parse_time(e.get("checked"))
        if last and last > now() - dt.timedelta(hours=hours):
            continue
        prod, shop = S.detail(e["item"]["pid"])
        n += 1
        if prod is None:                 # 요청 실패 또는 글 삭제: 두 번 연속이면 지움
            e["fail"] = e.get("fail", 0) + 1
            fails += 1
            if e["fail"] >= 2:
                st["items"].pop(key, None)
            if fails >= 5:               # 번개장터가 막는 중이면 이번엔 그만
                break
            continue
        fails = 0
        if prod.get("saleStatus") != "SELLING" or prod.get("isHidden"):
            st["items"].pop(key, None)
            continue
        e["prod"], e["checked"], e["fail"] = prod, iso(now()), 0
        e["item"]["price"] = prod.get("price", e["item"]["price"])
    return n


def prune(st):
    since = now() - dt.timedelta(days=DAYS)
    for key, e in list(st["items"].items()):
        t = S.parse_time(e["item"].get("updatedAt"))
        seen = S.parse_time(e.get("last_seen"))
        if (t and t < since) and (not seen or seen < now() - dt.timedelta(days=1)):
            st["items"].pop(key)
    st["notified"] = [p for p in st["notified"] if p in st["items"]]


def write_dashboard(rows, meta):
    raw = json.dumps({"rows": rows, "meta": meta}, ensure_ascii=False)
    tmp = BOARD + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(raw)
    os.replace(tmp, BOARD)
    data = raw.replace("</", "<\\/")
    with open(os.path.join(HERE, "dashboard_template.html"), encoding="utf-8") as f:
        page = f.read()
    page = page.replace("/*DATA*/null", data)
    tmp = DASH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(page)
    os.replace(tmp, DASH)


def publish():
    if not os.path.isdir(os.path.join(SITE, ".git")):
        return "사이트 저장소 없음"
    shutil.copyfile(DASH, os.path.join(SITE, "index.html"))
    if os.path.exists(BOARD):
        shutil.copyfile(BOARD, os.path.join(SITE, "board.json"))
    git = ["git", "-C", SITE]
    run = lambda *a: subprocess.run(git + list(a), capture_output=True, text=True, timeout=120)
    run("add", "-A")
    msg = "매물 갱신 " + dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    has_head = run("rev-parse", "--verify", "HEAD").returncode == 0
    c = run("commit", "-q", "--allow-empty", "-m", msg, *(["--amend"] if has_head else []))
    if c.returncode != 0:
        return "커밋 실패: " + (c.stderr or c.stdout).strip()[:200]
    p = run("push", "-q", "--force", "origin", "HEAD:main")
    return "사이트 올림" if p.returncode == 0 else "올리기 실패: " + p.stderr.strip()[:200]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--seed", action="store_true")
    ap.add_argument("--no-notify", action="store_true")
    ap.add_argument("--offline", action="store_true", help="번개장터에 요청하지 않고 저장된 매물로 다시 판정만")
    ap.add_argument("--models", default="11,12,13,14,15,16,17")
    ap.add_argument("--skip-if-recent", type=int, default=0, metavar="분",
                    help="마지막 갱신이 이 분 안이면 건너뜀 (GitHub 예비 예약이 정시 실행과 겹칠 때)")
    args = ap.parse_args()
    local = dt.datetime.now()
    if local.hour in QUIET and not (args.force or args.seed):
        print(f"{local:%m-%d %H:%M} 쉬는 시간이라 건너뜀")
        return
    t0 = time.time()
    st = load_state()
    last = S.parse_time(((st.get("runs") or [{}])[-1]).get("at"))
    if args.skip_if_recent and last and now() - last < dt.timedelta(minutes=args.skip_if_recent):
        print(f"{local:%m-%d %H:%M} {int((now() - last).total_seconds() // 60)}분 전에 갱신해서 건너뜀")
        return
    prices, private, date, src = S.load_prices()
    before = set(st["items"])
    if args.offline:
        found = fetched = rechecked = 0
    else:
        found, fetched = collect(st, prices, args)
        # 번개장터가 막혀서 하나도 못 받았으면 판매 확인을 건너뛴다 (멀쩡한 매물을 지우지 않게)
        rechecked = recheck(st, prices, private) if S.BJ["ok"] else 0
        if not S.BJ["ok"]:
            print("! 번개장터 응답 없음: 이번엔 예전 매물로만 판정")
        try:
            merge_karrot(st)
        except Exception as err:             # 당근 쪽 문제로 번개장터 갱신까지 멈추지 않게
            print("! 당근 처리 오류:", repr(err))
    prune(st)
    added = set(st["items"]) - before
    removed = len(before - set(st["items"]))

    rows = []
    for key, e in st["items"].items():
        if key.startswith("dg") and S.parse_time(e["checked"]) < now() - dt.timedelta(hours=12):
            continue                       # 오래 확인 못 한 당근 매물은 안 보여줌
        r = evaluate(e, prices, private)
        if r and (r["diff"] is None or r["diff"] >= -FAR or r["bait"]):
            rows.append(r)
    rows.sort(key=lambda r: -(r["diff"] if r["diff"] is not None else -10**9))
    uniq, seen = [], {}
    for r in rows:                         # 같은 가게가 여러 계정으로 올린 같은 글은 하나로
        k = (r["title"].strip(), r["price"])
        if k in seen:
            seen[k]["dups"] += 1
            continue
        r["dups"] = 1
        seen[k] = r
        uniq.append(r)
    rows = uniq

    new_good = [r for r in rows if r["diff"] is not None and r["diff"] >= NOTIFY_MIN and not r["bait"]
                and str(r["pid"]) not in st["notified"]]
    if new_good and not args.no_notify:
        top = new_good[0]
        more = f" 외 {len(new_good) - 1}개" if len(new_good) > 1 else ""
        notify(f"단가 이하 새 매물 {len(new_good)}개",
               f"{top['model']} {top['cap']} {top['price']:,}원 · 단가보다 {top['diff']:,}원 싸게{more}")
    new_rows = sum(1 for r in rows if str(r["pid"]) in added)
    sent = discord(new_good, rows, new_rows, removed) if new_good and not args.offline else None
    if sent is not False:                  # 전송 실패면 다음 회차에 다시 보냄
        st["notified"] += [str(r["pid"]) for r in new_good]

    meta = {"updated": iso(now()), "sheet_date": date, "sheet_src": src, "near": NEAR, "far": FAR, "fee": S.BUYER_FEE,
            "tracked": len(st["items"]), "found": found, "fetched": fetched, "rechecked": rechecked,
            "karrot": {**{x: (st.get("karrot") or {}).get(x) for x in ("at", "blocked", "found", "local", "diag")},
                       "areas": [a[0] for a in K.AREAS]},
            "next_min": 60, "prices": {k: {"caps": v["caps"], "ded": v["ded"]} for k, v in prices.items()}}
    write_dashboard(rows, meta)
    pub = publish()
    st["runs"] = (st.get("runs") or [])[-50:] + [{"at": iso(now()), "found": found, "fetched": fetched,
                                                   "rechecked": rechecked, "rows": len(rows), "new": len(new_good)}]
    save_state(st)
    good = sum(1 for r in rows if r["diff"] is not None and r["diff"] >= 0 and not r["bait"])
    print(f"{local:%m-%d %H:%M} 매물 {found}개 확인, 상세 {fetched}+{rechecked}번 요청, "
          f"단가 이하 {good}개, 새 알림 {len(new_good)}개, 디스코드 {({True: '보냄', False: '실패'}).get(sent, '-')}, {pub} ({time.time() - t0:.0f}초)")


if __name__ == "__main__":
    main()
