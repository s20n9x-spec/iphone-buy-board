#!/usr/bin/env python3
"""이 Mac에서 당근 매물을 모아 karrot.json 으로 올린다 (launchd 가 2시간마다 실행).
당근이 클라우드 접속은 받지 않아서 Mac에서만 돈다. 막히면(403/429/202) 우회하지 않고 하루 쉰다."""
import datetime as dt, json, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import scan as S, watch as W

STATE = os.path.join(HERE, "data", "karrot_state.json")
OUT = os.path.join(HERE, "karrot.json")


def git(*a):
    return subprocess.run(["git", "-C", HERE, *a], capture_output=True, text=True, timeout=120)


def main():
    print(f"--- {dt.datetime.now():%m-%d %H:%M}")
    try:
        with open(STATE, encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        st = {"items": {}, "notified": []}
    before = dict(st.get("karrot") or {})
    prices, private, *_ = S.load_prices()
    W.collect_karrot(st, prices, private, range(11, 18), "--force" in sys.argv)
    if (st.get("karrot") or {}) == before:
        print("아직 차례가 아니거나 쉬는 중")
        return
    W.prune(st)
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    for path in (STATE, OUT):
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"items": st["items"], "notified": [], "karrot": st["karrot"]}, f, ensure_ascii=False, indent=0)
        os.replace(path + ".tmp", path)
    git("add", "karrot.json")
    c = git("commit", "-q", "-m", "당근 매물 갱신", "--", "karrot.json")
    r = git("pull", "-q", "--rebase", "--autostash")
    p = git("push", "-q")
    bad = [x.stderr.strip()[:200] for x in (c, r, p) if x.returncode]
    print("! 올리기 실패: " + " / ".join(bad) if bad else f"올림: {len(st['items'])}개")


if __name__ == "__main__":
    main()
