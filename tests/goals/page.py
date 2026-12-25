"""Writes the scorecard into GOALS.md and draws dist/results.html from the history."""
import json
import re

from tests.goals import score

RESULTS = score.HERE.parents[1] / "dist" / "results.html"
START, END = "<!-- scorecard: written by python -m tests.goals -->", "<!-- end of the scorecard -->"


def write(entries):
    write_goals(entries)
    RESULTS.parent.mkdir(exist_ok=True)
    keep = [{k: e.get(k) for k in ("kind", "time", "commit", "change", "total", "categories", "summary", "problems")} for e in entries]
    most = {c: sum(g.points for g in score.ITEMS.values() if g.category == c) for c in score.CATEGORIES}
    data = json.dumps(dict(entries=keep, names=score.CATEGORIES, most=most), ensure_ascii=False).replace("<", "\\u003c")
    RESULTS.write_text(PAGE.replace("/*DATA*/null", data), encoding="utf-8")


def _row(cells):
    return "| " + " | ".join(str(c).replace("|", "/").replace("\n", " ") for c in cells) + " |"


def write_goals(entries):
    """Only the part between the two marks. Everything else in GOALS.md is written by hand."""
    text = score.GOALS.read_text(encoding="utf-8") if score.GOALS.exists() else f"{START}\n{END}\n"
    measured, review = next((e for e in reversed(entries) if e["kind"] == "measured"), None), score.last_review(entries)
    rows = []
    for title, e in (("The reviewer's grade (this is the one that counts)", review), ("Measured last", measured)):
        rows.append(f"**{title}: " + (f"{e['total']:.1f} of 100**, {e['time'][:10]}, commit `{e['commit']}`" if e else "none yet**"))
        rows.append("")
    if measured:
        rows += [_row(("Goal", "Points", "Measured", "Reviewer", "Evidence")), "|---|---|---|---|---|"]
        for c, name in score.CATEGORIES.items():
            goals = {i: g for i, g in score.ITEMS.items() if g.category == c}
            rows.append(_row((f"**{name}**", f"**{sum(g.points for g in goals.values()):g}**", f"**{measured['categories'][c]:g}**",
                              f"**{review['categories'][c]:g}**" if review else "", "")))
            for i, g in goals.items():
                m, r = measured["items"][i], review["items"][i] if review else None
                newer = review and review["time"] >= measured["time"]
                why = r["why"] if g.judged and r else m["why"] + (f". Reviewer: {r['why']}" if newer and r and abs(r["points"] - m["points"]) >= 0.05 else "")
                rows.append(_row((g.what, f"{g.points:g}", "" if g.judged else f"{m['points']:.1f}", f"{r['points']:.1f}" if r else "", why)))
        rows.append("")
    if review:
        rows += ["**The biggest problems that the reviewer found**", ""] + [f"{n}. {p}" for n, p in enumerate(review["problems"], 1)] + [""]
    new = f"{START}\n" + "\n".join(rows) + END
    text = re.sub(re.escape(START) + ".*?" + re.escape(END), lambda _: new, text, count=1, flags=re.S)
    score.GOALS.write_text(text, encoding="utf-8", newline="\n")


PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Moji on the way to 9 out of 10</title>
<style>
:root { color-scheme: light; --page:#f9f9f9; --surface:#fff; --ink:#191919; --soft:#666; --grid:#e7e7e7; --axis:#c2c2c2;
        --line:#257de0; --review:#f47230; --edge:rgba(11,11,11,.1) }
@media (prefers-color-scheme: dark) { :root { color-scheme: dark; --page:#0b0b0b; --surface:#191919; --ink:#efefef; --soft:#9c9c9c;
        --grid:#303030; --axis:#474747; --line:#338ced; --review:#e76624; --edge:rgba(255,255,255,.1) } }
* { box-sizing: border-box }
body { margin: 0 auto; max-width: 1080px; padding: 32px 20px 60px; background: var(--page); color: var(--ink); font: 15px/1.5 system-ui, "Segoe UI", sans-serif }
h1 { font-size: 24px; margin: 0 0 4px } h2 { font-size: 16px; margin: 32px 0 10px } p { margin: 0 }
.soft { color: var(--soft) }
.card { background: var(--surface); border: 1px solid var(--edge); border-radius: 10px; padding: 16px }
.tiles { display: flex; flex-wrap: wrap; gap: 12px; margin-top: 20px } .tiles .card { flex: 1 1 200px }
.big { font-size: 34px; font-weight: 600; line-height: 1.2 } .big small { font-size: 16px; font-weight: 400; color: var(--soft) }
.small { display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); gap: 12px }
.small b { font-weight: 600 } .small .card { padding: 12px 14px 6px }
.key { display: flex; gap: 18px; font-size: 13px; color: var(--soft); margin-bottom: 6px }
.key i { display: inline-block; vertical-align: middle; margin-right: 6px }
svg { display: block; width: 100%; height: auto; overflow: visible } svg text { fill: var(--soft); font-size: 12px }
.scroll { overflow-x: auto } table { border-collapse: collapse; width: 100%; font-size: 13px }
th, td { text-align: right; padding: 7px 8px; border-bottom: 1px solid var(--grid); font-variant-numeric: tabular-nums; vertical-align: top }
th { color: var(--soft); font-weight: 500 } th.l, td.l { text-align: left } td.what { min-width: 240px } td.l { white-space: nowrap } td.what { white-space: normal }
#tip { position: fixed; pointer-events: none; display: none; max-width: 320px; background: var(--surface); border: 1px solid var(--axis);
       border-radius: 8px; padding: 9px 12px; font-size: 13px; box-shadow: 0 4px 14px rgba(0,0,0,.18) }
</style></head><body>
<h1>Moji on the way to 9 out of 10</h1>
<p class="soft">Every step of the work, with what changed. The reviewer's grade is the one that counts. The goal is 90 of 100 points.</p>
<div class="tiles" id="tiles"></div>
<h2>Total points</h2>
<div class="card"><div class="key"><span><i style="width:16px;height:2px;background:var(--line)"></i>Measured</span>
<span><i style="width:9px;height:9px;background:var(--review);transform:rotate(45deg)"></i>Reviewer's grade</span></div><div id="total"></div></div>
<h2>Each category</h2><div class="small" id="parts"></div>
<h2>The biggest problems left</h2><div class="card" id="problems"></div>
<h2>What changed at each step</h2><div class="card scroll"><table id="table"></table></div>
<div id="tip"></div>
<script>
const {entries: all, names, most} = /*DATA*/null, entries = all.filter(e => e.kind != "undone");  // undone tries are only in the table
const el = (tag, text, cls) => { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e };
const svg = (tag, more) => { const e = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const k in more) e.setAttribute(k, more[k]); return e };
const $ = id => document.getElementById(id), tip = $("tip"), nice = v => (Math.round(v * 10) / 10).toString();
const step = i => `Step ${i + 1}, ${entries[i].time.replace("T", " ")}`;
function show(event, i, value, limit) {
  tip.replaceChildren(el("b", `${nice(value)} of ${limit}`), el("div", entries[i].kind == "review" ? "Reviewer's grade" : "Measured"),
                      el("div", entries[i].change), el("div", step(i), "soft"));
  tip.style.display = "block";
  tip.style.left = Math.min(event.clientX + 14, innerWidth - tip.offsetWidth - 8) + "px";
  tip.style.top = Math.min(event.clientY + 14, innerHeight - tip.offsetHeight - 8) + "px";
}
function chart(where, value, limit, w, h, target) {
  const left = 30, right = 40, top = 10, bottom = 22, n = entries.length;
  const x = i => n < 2 ? (left + w - right) / 2 : left + (w - left - right) * i / (n - 1), y = v => top + (h - top - bottom) * (1 - v / limit);
  const s = svg("svg", {viewBox: `0 0 ${w} ${h}`, role: "img", "aria-label": "Points at each step. The table below has the same numbers."});
  const text = (t, tx, ty, anchor) => { const e = svg("text", {x: tx, y: ty, "text-anchor": anchor}); e.textContent = t; s.append(e) };
  for (const v of target ? [0, 25, 50, 75, 100] : [0, limit]) {
    s.append(svg("line", {x1: left, x2: w - right, y1: y(v), y2: y(v), stroke: v ? "var(--grid)" : "var(--axis)"}));
    text(v, left - 7, y(v) + 4, "end");
  }
  if (target) { s.append(svg("line", {x1: left, x2: w - right, y1: y(target), y2: y(target), stroke: "var(--soft)", "stroke-dasharray": "4 4"}));
                text(`goal ${target}`, w - right + 4, y(target) + 4, "start") }
  if (n) { text("1", x(0), h - 5, "middle"); if (n > 1) text(n, x(n - 1), h - 5, "middle") }
  const line = entries.map((e, i) => [e, i]).filter(([e]) => e.kind == "measured");
  s.append(svg("polyline", {points: line.map(([e, i]) => `${x(i)},${y(value(e))}`).join(" "), fill: "none", stroke: "var(--line)", "stroke-width": 2, "stroke-linejoin": "round"}));
  const hair = svg("line", {y1: top, y2: h - bottom, stroke: "var(--axis)", visibility: "hidden"}); s.append(hair);
  entries.forEach((e, i) => {
    const ring = {stroke: "var(--surface)", "stroke-width": 2};
    if (e.kind == "review") s.append(svg("rect", {x: x(i) - 5, y: y(value(e)) - 5, width: 10, height: 10, transform: `rotate(45 ${x(i)} ${y(value(e))})`, fill: "var(--review)", ...ring}));
    else if (n < 40 || i == line.at(-1)[1]) s.append(svg("circle", {cx: x(i), cy: y(value(e)), r: 5, fill: "var(--line)", ...ring}));
  });
  const over = svg("rect", {x: 0, y: 0, width: w, height: h, fill: "transparent"}); s.append(over);
  over.addEventListener("pointermove", ev => {
    if (!n) return;
    const box = s.getBoundingClientRect(), px = (ev.clientX - box.left) * w / box.width;
    let i = 0; entries.forEach((_, k) => { if (Math.abs(x(k) - px) < Math.abs(x(i) - px)) i = k });
    hair.setAttribute("x1", x(i)); hair.setAttribute("x2", x(i)); hair.setAttribute("visibility", "visible"); show(ev, i, value(entries[i]), limit);
  });
  over.addEventListener("pointerleave", () => { tip.style.display = "none"; hair.setAttribute("visibility", "hidden") });
  where.append(s);
}
const last = kind => entries.filter(e => e.kind == kind).at(-1), review = last("review"), measured = last("measured");
for (const [title, e] of [["Reviewer's grade", review], ["Measured last", measured]]) {
  const card = el("div", null, "card"), big = el("div", e ? nice(e.total) : "none yet", "big");
  if (e) big.append(el("small", " of 100")); card.append(el("div", title, "soft"), big); $("tiles").append(card);
}
chart($("total"), e => e.total, 100, 1000, 300, 90);
for (const c in names) {
  const card = el("div", null, "card"), head = el("div"), now = entries.at(-1);
  head.append(el("b", names[c]), el("span", now ? ` ${nice(now.categories[c])} of ${most[c]}` : "", "soft")); card.append(head);
  chart(card, e => e.categories[c], most[c], 230, 110); $("parts").append(card);
}
if (review) { const list = el("ol"); list.style.margin = "0"; review.problems.forEach(p => list.append(el("li", p))); $("problems").append(list) }
else $("problems").append(el("p", "The reviewer hasn't graded Moji yet.", "soft"));
const head = el("tr"); [["Step", "l"], ["When", "l"], ["What changed", "l"], ["Total"], ...Object.values(names).map(t => [t])].forEach(([t, c]) => head.append(el("th", t, c)));
$("table").append(head);
all.map((e, i) => [e, i]).reverse().forEach(([e, i]) => {
  const before = all.slice(0, i).filter(b => b.kind == (e.kind == "undone" ? "measured" : e.kind)).at(-1), row = el("tr"), change = before ? e.total - before.total : 0;
  if (e.kind == "undone") row.className = "soft";
  row.append(el("td", e.kind == "undone" ? "undone" : entries.indexOf(e) + 1, "l"), el("td", e.time.replace("T", " "), "l"), el("td", `${e.change} (${e.commit})`, "l what"),
             el("td", nice(e.total) + (Math.abs(change) >= 0.05 ? ` (${change > 0 ? "+" : "−"}${nice(Math.abs(change))})` : "")),
             ...Object.keys(names).map(c => el("td", nice(e.categories[c]))));
  $("table").append(row);
});
</script></body></html>
"""
