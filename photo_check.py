#!/usr/bin/env python3
"""새 매물 사진 확인 도구 (이 Mac의 클로드 예약 작업이 매시간 쓴다)

  python3 photo_check.py new            단가 이하·5만 이내 중 아직 사진을 안 본 매물의 사진을 모아 한 장으로 만든다
  python3 photo_check.py apply 파일.json 확인 결과를 photos.json 에 합치고 올린다
"""
import json, os, re, shutil, subprocess, sys, tempfile, time, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PHOTOS = os.path.join(HERE, "photos.json")
BOARD = "https://s20n9x-spec.github.io/iphone-buy-board/board.json"
WORK = os.path.join(tempfile.gettempdir(), "junggo-photos")
FFMPEG = shutil.which("ffmpeg") or os.path.expanduser("~/Desktop/쇼츠공장/.tools/bin/ffmpeg")
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"}
NEAR, MAX_ITEMS, MAX_PHOTOS, S = 50000, 8, 8, 480


def load():
    with open(PHOTOS, encoding="utf-8") as f:
        return json.load(f)


def git(*a):
    return subprocess.run(["git", "-C", HERE, *a], capture_output=True, text=True, timeout=120)


def fetch(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
        return r.read()


def new():
    g = git("pull", "-q", "--ff-only")
    if g.returncode:
        print("! git pull 실패:", g.stderr.strip()[:200])
    seen = load()
    d = json.loads(fetch(f"{BOARD}?t={int(time.time())}"))
    rows = [r for r in d["rows"] if not r["bait"] and r["diff"] is not None and r["diff"] >= -NEAR
            and str(r["pid"]) not in seen and re.match(r"https://media\.bunjang\.co\.kr/", r["img"] or "")]
    if not rows:
        print("새 매물 없음")
        return
    print(f"새 매물 {len(rows)}개" + (f" (이번엔 {MAX_ITEMS}개만)" if len(rows) > MAX_ITEMS else ""))
    shutil.rmtree(WORK, ignore_errors=True)
    os.makedirs(WORK)
    for r in rows[:MAX_ITEMS]:
        pid, cells = str(r["pid"]), []
        for k in range(1, MAX_PHOTOS + 1):
            url = re.sub(r"(/product/\d+_)\d+(_)", lambda m: f"{m[1]}{k}{m[2]}", r["img"])
            url = re.sub(r"_w\d+", "_w720", url)
            try:
                raw = fetch(url)
            except urllib.error.HTTPError as e:
                if e.code in (403, 429):
                    print(f"! 번개장터가 막음(HTTP {e.code}): 여기서 멈춤")
                    return
                break
            except Exception:
                break
            src, jpg, cell = (os.path.join(WORK, f"{pid}_{k}{x}") for x in (".webp", ".jpg", "_c.jpg"))
            with open(src, "wb") as f:
                f.write(raw)
            subprocess.run(["sips", "-s", "format", "jpeg", src, "--out", jpg], capture_output=True)
            subprocess.run([FFMPEG, "-loglevel", "error", "-y", "-i", jpg, "-vf",
                            f"scale={S}:{S}:force_original_aspect_ratio=decrease,pad={S+6}:{S+6}:(ow-iw)/2:(oh-ih)/2:gray,format=yuvj420p",
                            "-frames:v", "1", cell], capture_output=True)
            if os.path.exists(cell):
                cells.append(cell)
            time.sleep(0.2)
        sheet = os.path.join(WORK, f"{pid}.jpg")
        if cells:
            for i, c in enumerate(cells):
                os.replace(c, os.path.join(WORK, f"t{i:02d}.jpg"))
            cols = min(4, len(cells))
            subprocess.run([FFMPEG, "-loglevel", "error", "-y", "-start_number", "0", "-i", os.path.join(WORK, "t%02d.jpg"),
                            "-vf", f"tile={cols}x{-(-len(cells) // cols)}", "-frames:v", "1", sheet], capture_output=True)
            for i in range(len(cells)):
                os.remove(os.path.join(WORK, f"t{i:02d}.jpg"))
        print(f"\n== {pid} | {r['model']} {r['cap']} | 지금 판정: {r['state']} | 배터리 {r['batt']} | 총비용 {r['cost']:,} | 단가 {r['est']:,} | 차이 {r['diff']:,}")
        print("제목:", r["title"])
        print("설명:", r["desc"].replace("\n", " / ")[:500])
        print("모음 사진:", sheet if cells else "(사진 못 받음)", f"| 확대용 원본: {WORK}/{pid}_1.jpg ~ {len(cells)}")


def apply(path):
    with open(path, encoding="utf-8") as f:
        add = json.load(f)
    for k, v in add.items():
        if not re.fullmatch(r"\d{6,12}", k) or not isinstance(v, dict) or set(v) - {"add", "note", "hide"}:
            sys.exit(f"형식 오류: {k}")
        if any(not isinstance(v.get(x, ""), str) or len(v.get(x, "")) > 200 for x in ("add", "note")) or not v.get("note"):
            sys.exit(f"add/note 확인 필요: {k}")
    git("pull", "-q", "--ff-only")
    p = load()
    p.update(add)
    with open(PHOTOS, "w", encoding="utf-8") as f:
        json.dump(p, f, ensure_ascii=False, indent=1)
    import watch as W, scan as SC
    prices, private, *_ = SC.load_prices()
    d = json.loads(fetch(f"{BOARD}?t={int(time.time())}"))
    for r in d["rows"]:
        if str(r["pid"]) not in add:
            continue
        x = W.evaluate({"item": {"pid": r["pid"], "name": r["title"], "price": r["price"], "updatedAt": r["updated"]},
                        "prod": {"description": r["desc"], "trade": {"shippingSpecs": {"DEFAULT": {"fee": r["ship"]}}}},
                        "first_seen": ""}, prices, private)
        print(r["pid"], r["model"], r["cap"], f"{r['state']} {r['est']} ({r['diff']}) →",
              f"{x['state']} {x['est']} ({x['diff']})" if x else "목록에서 뺌", "|", add[str(r["pid"])]["note"])
    git("add", "photos.json")
    c = git("commit", "-q", "-m", f"사진 확인 {len(add)}개", "-m", "Co-Authored-By: Claude Code <noreply@anthropic.com>", "--", "photos.json")
    q = git("push", "-q")
    print("올림: 2~3분 뒤 사이트에 반영" if c.returncode == 0 and q.returncode == 0 else "! 올리기 실패: " + (c.stderr + q.stderr).strip()[:300])


if __name__ == "__main__":
    if sys.argv[1:] == ["new"]:
        new()
    elif len(sys.argv) == 3 and sys.argv[1] == "apply":
        apply(sys.argv[2])
    else:
        sys.exit(__doc__)
