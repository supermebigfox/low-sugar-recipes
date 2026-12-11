#!/usr/bin/env python3
"""随机生成每日菜单（带搭配约束），写回 index.html 的 SCHEDULE 区段。
规则：早餐单出；午/晚 = 主菜+素菜+主食；汤每天 1 次只作配汤、午晚轮换；
午晚主菜不同蛋白类别；各池最小重复间隔；午/晚餐碳水尽量落在 45-80 g。
2026-12-13 及以前的已定菜单保持不变，从 2026-12-14 开始随机重排。"""
import json, os, re, random, datetime, sys

BASE = os.path.dirname(os.path.abspath(__file__))
KEEP_UNTIL = "2026-12-13"
START = datetime.date(2026, 12, 14)
END = datetime.date(2027, 5, 31)
GAPS = {"breakfasts": 15, "mains": 12, "vegs": 10, "soups": 10, "staples": 4}
SEED = 20261214

data = json.load(open(f"{BASE}/recipes.json", encoding="utf-8"))
BYID = {}
for pool in data:
    for d in data[pool]:
        BYID[d["id"]] = d

html = open(f"{BASE}/index.html", encoding="utf-8").read()
m = re.search(r"/\* === SCHEDULE_START === \*/\nconst SCHEDULE = (.*?);\n/\* === SCHEDULE_END === \*/", html, re.S)
sched = json.loads(m.group(1))
kept = {k: v for k, v in sched.items() if k <= KEEP_UNTIL}
print("kept days:", len(kept), "max kept:", max(kept))

rng = random.Random(SEED)
weights = {}  # dish id -> 权重：刚被选到 = 100，每天衰减，权重越高越难再被选到
DECAY = 0.90          # 每天权重 ×0.90，约 22 天后降到 10 以下
HARD_GAP = 3          # 硬底线：3 天内绝不重复（天）
last_used = {}

# seed from kept days: 越接近今天权重越高
for iso in sorted(kept):
    e = kept[iso]
    ordinal = datetime.date.fromisoformat(iso).toordinal()
    ids = [e["b"], *e["l"], *e["d"]] + ([e["soup"]] if e.get("soup") else [])
    age = datetime.date(2026, 12, 13).toordinal() - ordinal
    for i in ids:
        last_used[i] = ordinal
        weights[i] = 100 * (DECAY ** age)

class NoCandidate(Exception):
    pass

def pick(pool, ordinal, extra_ok=None):
    ids = [d["id"] for d in data[pool]]
    cands = [i for i in ids
             if ordinal - last_used.get(i, -10 ** 9) > HARD_GAP
             and (extra_ok is None or extra_ok(i))]
    if not cands:  # 实在没菜可挑时放宽硬底线
        cands = [i for i in ids if extra_ok is None or extra_ok(i)]
    if not cands:  # 约束本身无解（如主食碳水带装不下）→ 整天重摇
        raise NoCandidate(pool)
    ws = [1.0 / (1.0 + weights.get(i, 0.0)) for i in cands]
    choice = rng.choices(cands, weights=ws, k=1)[0]
    last_used[choice] = ordinal
    weights[choice] = 100.0
    return choice

def decay_weights():
    for k in list(weights):
        weights[k] *= DECAY
        if weights[k] < 0.5: del weights[k]

def meal_total(main, veg, staple, soup=None):
    t = BYID[main]["carb"] + BYID[veg]["carb"] + BYID[staple]["carb"]
    return t + (BYID[soup]["carb"] if soup else 0)

out = dict(kept)
day = START
soup_side = "dinner" if kept[max(kept)]["s"] == "lunch" else "lunch"
while day <= END:
    iso = day.isoformat(); o = day.toordinal()
    for attempt in range(100):
        saved_weights, saved_last = dict(weights), dict(last_used)
        try:
            b = pick("breakfasts", o)
            lm = pick("mains", o)
            dm = pick("mains", o, extra_ok=lambda i: BYID[i]["cat"] != BYID[lm]["cat"])
            lv = pick("vegs", o)
            dv = pick("vegs", o, extra_ok=lambda i: i != lv)
            soup = pick("soups", o)
            # staples: prefer choices that put each meal's carbs in 45-80
            def staple_ok(total_without):
                def f(i):
                    return 45 <= total_without + BYID[i]["carb"] <= 80
                return f
            lt = pick("staples", o, extra_ok=staple_ok(BYID[lm]["carb"] + BYID[lv]["carb"] + (BYID[soup]["carb"] if soup_side == "lunch" else 0)))
            dt_ = pick("staples", o, extra_ok=lambda i: i != lt and 45 <= BYID[dm]["carb"] + BYID[dv]["carb"] + BYID[i]["carb"] + (BYID[soup]["carb"] if soup_side == "dinner" else 0) <= 80)
            break
        except NoCandidate:
            weights.clear(); weights.update(saved_weights)
            last_used.clear(); last_used.update(saved_last)
    else:
        raise RuntimeError(f"{iso}: 100 次重摇仍排不出合格菜单")
    out[iso] = {"b": b, "l": [lm, lv, lt], "d": [dm, dv, dt_], "s": soup_side, "soup": soup}
    soup_side = "dinner" if soup_side == "lunch" else "lunch"
    decay_weights()
    day += datetime.timedelta(days=1)

# ---- validation ----
errs = []
seen = {}
mingap = {p: 10 ** 9 for p in GAPS}
inband = tot = 0
for iso in sorted(out):
    e = out[iso]; o = datetime.date.fromisoformat(iso).toordinal()
    if not (e["b"] and len(e["l"]) == 3 and len(e["d"]) == 3 and e.get("soup")):
        errs.append(f"{iso} structure")
    if BYID[e["l"][0]]["cat"] == BYID[e["d"][0]]["cat"]:
        errs.append(f"{iso} same main cat")
    for pool, ids in [("breakfasts", [e["b"]]), ("mains", [e["l"][0], e["d"][0]]),
                      ("vegs", [e["l"][1], e["d"][1]]), ("soups", [e["soup"]]),
                      ("staples", [e["l"][2], e["d"][2]])]:
        for i in ids:
            if i in seen: mingap[pool] = min(mingap[pool], o - seen[i])
            seen[i] = o
    for key, withsoup in (("l", e["s"] == "lunch"), ("d", e["s"] == "dinner")):
        t = meal_total(e[key][0], e[key][1], e[key][2], e["soup"] if withsoup else None)
        tot += 1; inband += 45 <= t <= 80
print("days total:", len(out), "| errors:", errs[:5], "| min gaps:", mingap,
      "| lunch/dinner in carb band:", f"{inband}/{tot}")

new_html = html.replace(m.group(1), json.dumps(out, ensure_ascii=False, separators=(",", ":")))
open(f"{BASE}/index.html", "w", encoding="utf-8").write(new_html)
print("SCHEDULE rewritten in index.html")
for iso in ["2026-11-25", "2026-11-26", "2026-12-01", "2026-12-24"]:
    e = out[iso]
    names = lambda ids: " + ".join(BYID[i]["name"] for i in ids)
    print(iso, "早:", BYID[e["b"]]["name"], "| 午:", names(e["l"]), "| 晚:", names(e["d"]),
          "| 汤@", e["s"], BYID[e["soup"]]["name"])
