"""Build /mnt/user-data/outputs/SPRINT-showcase.html — one self-contained page that shows the whole project."""
import base64
import csv
import html
import json
import os
import subprocess
import sys

ROOT = "/home/claude/SPRINT-Protocol"
ASSETS = "/home/claude/deck_build/assets"
SITE = "/home/claude/site"
OUT = "/mnt/user-data/outputs/SPRINT-showcase.html"
NAVY, TEAL, RED, AMBER, GREY = "#2c3e50", "#1abc9c", "#e74c3c", "#f39c12", "#7f8c8d"

esc = html.escape


def b64(path):
    with open(path, "rb") as f:
        return "data:image/png;base64," + base64.b64encode(f.read()).decode()


def b64jpg(path):
    with open(path, "rb") as f:
        return "data:image/jpeg;base64," + base64.b64encode(f.read()).decode()


def svg_sequence():
    """Static sequence diagram (no external library needed)."""
    o = ['<svg class="chart diag" viewBox="0 0 720 365" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="one exchange between player and server">',
         '<defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#7f8c8d"/></marker></defs>']
    for x, name, col in ((140, "Player's computer", "#1abc9c"), (580, "Game server", "#2c3e50")):
        o.append(f'<rect x="{x - 95}" y="14" width="190" height="34" rx="8" fill="{col}"/><text x="{x}" y="36" text-anchor="middle" fill="#fff" font-weight="700" font-size="14">{name}</text>')
        o.append(f'<line x1="{x}" y1="48" x2="{x}" y2="330" stroke="#95a5a6" stroke-dasharray="5 5"/>')
    steps = [(80, "self", 140, "key pressed → own move shown at once (prediction)", "#1abc9c"),
             (130, "right", None, "INPUT: last K key presses + ack bitfield (60/s)", "#1abc9c"),
             (180, "self", 580, "apply new inputs in order, advance the world", "#2c3e50"),
             (230, "left", None, "SNAPSHOT: only what changed + reliable events (30/s)", "#a78bfa"),
             (285, "self", 140, "compare with server position, replay unconfirmed keys (reconciliation)", "#1abc9c")]
    for y, kind, x, label, col in steps:
        if kind == "self":
            right = x < 400
            o.append(f'<path d="M{x} {y} h {40 if right else -40} v 22 h {-40 if right else 40}" fill="none" stroke="{col}" stroke-width="2.5" marker-end="url(#arr)"/>')
            o.append(f'<text x="{x + 48 if right else x - 48}" y="{y + 15}" text-anchor="{"start" if right else "end"}" font-size="11" fill="#5d6d7e">{esc(label)}</text>')
        else:
            x1, x2 = (140, 580) if kind == "right" else (580, 140)
            o.append(f'<line x1="{x1}" y1="{y}" x2="{x2}" y2="{y}" stroke="{col}" stroke-width="2.5" marker-end="url(#arr)"/>')
            o.append(f'<text x="360" y="{y - 8}" text-anchor="middle" font-size="12" fill="{col}" font-weight="600">{esc(label)}</text>')
    o.append('<text x="360" y="355" text-anchor="middle" font-size="12" fill="#5d6d7e">the player never waits for the server before moving; the server only confirms or corrects</text></svg>')
    return "".join(o)


def svg_states():
    o = ['<svg class="chart diag" viewBox="0 0 720 230" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="connection state machine">',
         '<defs><marker id="arr2" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#7f8c8d"/></marker></defs>']
    for x, name, col in ((120, "CONNECTING", "#f39c12"), (360, "PLAYING", "#1abc9c"), (600, "LEAVING", "#e74c3c")):
        o.append(f'<rect x="{x - 65}" y="90" width="130" height="46" rx="23" fill="{col}"/><text x="{x}" y="119" text-anchor="middle" fill="#fff" font-weight="700" font-size="14">{name}</text>')
    o.append('<line x1="187" y1="113" x2="293" y2="113" stroke="#7f8c8d" stroke-width="2" marker-end="url(#arr2)"/><text x="240" y="104" text-anchor="middle" font-size="10" fill="#5d6d7e">ACCEPT received</text>')
    o.append('<line x1="427" y1="113" x2="533" y2="113" stroke="#7f8c8d" stroke-width="2" marker-end="url(#arr2)"/><text x="480" y="104" text-anchor="middle" font-size="10" fill="#5d6d7e">DISCONNECT / timeout</text>')
    o.append('<path d="M90 90 C 65 40, 175 40, 150 90" fill="none" stroke="#7f8c8d" stroke-width="2" marker-end="url(#arr2)"/><text x="120" y="48" text-anchor="middle" font-size="11" fill="#5d6d7e">CONNECT every 250 ms</text>')
    o.append('<path d="M330 90 C 305 40, 415 40, 390 90" fill="none" stroke="#7f8c8d" stroke-width="2" marker-end="url(#arr2)"/><text x="360" y="48" text-anchor="middle" font-size="11" fill="#5d6d7e">INPUT 60/s · SNAPSHOT 30/s</text>')
    o.append('<line x1="40" y1="113" x2="43" y2="113" stroke="#7f8c8d" stroke-width="2" marker-end="url(#arr2)"/><circle cx="26" cy="113" r="8" fill="#2c3e50"/>')
    o.append('<line x1="667" y1="113" x2="690" y2="113" stroke="#7f8c8d" stroke-width="2" marker-end="url(#arr2)"/><circle cx="700" cy="113" r="8" fill="none" stroke="#2c3e50" stroke-width="3"/>')
    o.append('<text x="360" y="200" text-anchor="middle" font-size="11" fill="#5d6d7e">a session is the client\'s IP and port; foreign or malformed datagrams are dropped by the magic byte</text></svg>')
    return "".join(o)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


# ------------------------------------------------------------------ data
rows = list(csv.DictReader(open(f"{ROOT}/results/benchmark.csv")))
for r in rows:
    for k, v in r.items():
        try:
            r[k] = float(v)
        except (TypeError, ValueError):
            pass


def sel(exp, proto):
    return sorted([r for r in rows if r["experiment"] == exp and r["protocol"] == proto], key=lambda r: (r["loss_pct"], r["rtt_ms"]))


A = {p: sel("A_loss", p) for p in ("TCP baseline", "SPRINT", "SPRINT (no redundancy, K=1)")}
B = {p: sel("B_rtt", p) for p in ("TCP baseline", "SPRINT")}
D = {r["protocol"]: r for r in rows if r["experiment"] == "D_burst"}
C = [r for r in rows if r["experiment"] == "C_adapt"][0]
tl = list(csv.DictReader(open(f"{ROOT}/results/adaptation_timeline.csv")))
tl_t = [float(r["t_s"]) for r in tl]
tl_true = [float(r["true_loss_pct"]) for r in tl]
tl_est = [float(r["loss_estimate_pct"]) for r in tl]
tl_k = [float(r["K"]) for r in tl]


# ------------------------------------------------------------------ SVG charts
def nice_ticks(vmax, n=5):
    import math
    if vmax <= 0:
        return [0, 1]
    raw = vmax / n
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        step = m * mag
        if vmax / step <= n + 0.5:
            break
    ticks, v = [], 0.0
    while v <= vmax + 1e-9:
        ticks.append(round(v, 6))
        v += step
    return ticks


def svg_line(title, xlabel, ylabel, series, ylim=None, w=720, h=380, xticks=None, note=None):
    """series: list of dicts {name, x, y, color, dash?}"""
    L, R, T, Bm = 62, 18, 42, 58
    xs_all = [x for s in series for x in s["x"]]
    ys_all = [y for s in series for y in s["y"]]
    xmin, xmax = min(xs_all), max(xs_all)
    ymax = ylim if ylim else max(ys_all) * 1.12
    yt = nice_ticks(ymax)
    ymax = yt[-1]
    xt = xticks or sorted(set(xs_all))

    def X(x):
        return L + (x - xmin) / (xmax - xmin or 1) * (w - L - R)

    def Y(y):
        return T + (h - T - Bm) - (y / (ymax or 1)) * (h - T - Bm)

    o = [f'<svg class="chart" viewBox="0 0 {w} {h}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{esc(title)}">']
    o.append(f'<text class="title" x="{L}" y="22">{esc(title)}</text>')
    for v in yt:
        o.append(f'<line class="grid" x1="{L}" x2="{w - R}" y1="{Y(v):.1f}" y2="{Y(v):.1f}"/>')
        o.append(f'<text class="lbl" x="{L - 8}" y="{Y(v) + 4:.1f}" text-anchor="end">{v:g}</text>')
    for v in xt:
        o.append(f'<text class="lbl" x="{X(v):.1f}" y="{h - Bm + 18}" text-anchor="middle">{v:g}</text>')
    o.append(f'<line class="axis" x1="{L}" x2="{L}" y1="{T}" y2="{h - Bm}"/><line class="axis" x1="{L}" x2="{w - R}" y1="{h - Bm}" y2="{h - Bm}"/>')
    o.append(f'<text class="lbl" x="{(L + w - R) / 2:.0f}" y="{h - 14}" text-anchor="middle">{esc(xlabel)}</text>')
    o.append(f'<text class="lbl" transform="translate(16,{(T + h - Bm) / 2:.0f}) rotate(-90)" text-anchor="middle">{esc(ylabel)}</text>')
    for i, s in enumerate(series):
        pts = " ".join(f"{X(x):.1f},{Y(min(y, ymax)):.1f}" for x, y in zip(s["x"], s["y"]))
        dash = ' stroke-dasharray="6,5"' if s.get("dash") else ""
        o.append(f'<polyline fill="none" stroke="{s["color"]}" stroke-width="{s.get("width", 3)}"{dash} points="{pts}"/>')
        if not s.get("nopts"):
            for x, y in zip(s["x"], s["y"]):
                o.append(f'<circle class="pt" cx="{X(x):.1f}" cy="{Y(min(y, ymax)):.1f}" r="4.5" fill="{s["color"]}"><title>{esc(s["name"])}: x = {x:g}, y = {y:.2f}</title></circle>')
    # legend
    lx, ly = L + 12, T + 10
    for s in series:
        o.append(f'<line x1="{lx}" x2="{lx + 22}" y1="{ly + 5}" y2="{ly + 5}" stroke="{s["color"]}" stroke-width="3"{" stroke-dasharray=\"6,5\"" if s.get("dash") else ""}/>')
        o.append(f'<text x="{lx + 28}" y="{ly + 9}">{esc(s["name"])}</text>')
        ly += 18
    if note:
        o.append(f'<text class="lbl" x="{w - R}" y="{T - 6}" text-anchor="end">{esc(note)}</text>')
    o.append("</svg>")
    return "".join(o)


def svg_bars(title, ylabel, groups, w=720, h=360, fmt="{:.1f}"):
    """groups: list of (label, [(series, value, color), ...])"""
    L, R, T, Bm = 62, 18, 42, 58
    vals = [v for _, bars in groups for _, v, _ in bars]
    yt = nice_ticks(max(vals) * 1.2 if max(vals) > 0 else 1)
    ymax = yt[-1]
    n = len(groups)
    gw = (w - L - R) / n

    def Y(y):
        return T + (h - T - Bm) - (y / ymax) * (h - T - Bm)

    o = [f'<svg class="chart" viewBox="0 0 {w} {h}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{esc(title)}">']
    o.append(f'<text class="title" x="{L}" y="22">{esc(title)}</text>')
    for v in yt:
        o.append(f'<line class="grid" x1="{L}" x2="{w - R}" y1="{Y(v):.1f}" y2="{Y(v):.1f}"/><text class="lbl" x="{L - 8}" y="{Y(v) + 4:.1f}" text-anchor="end">{v:g}</text>')
    o.append(f'<line class="axis" x1="{L}" x2="{L}" y1="{T}" y2="{h - Bm}"/><line class="axis" x1="{L}" x2="{w - R}" y1="{h - Bm}" y2="{h - Bm}"/>')
    o.append(f'<text class="lbl" transform="translate(16,{(T + h - Bm) / 2:.0f}) rotate(-90)" text-anchor="middle">{esc(ylabel)}</text>')
    seen = []
    for gi, (label, bars) in enumerate(groups):
        bw = min(56, gw * 0.7 / max(1, len(bars)))
        start = L + gi * gw + (gw - bw * len(bars)) / 2
        for bi, (sname, v, color) in enumerate(bars):
            x = start + bi * bw
            o.append(f'<rect x="{x:.1f}" y="{Y(v):.1f}" width="{bw - 4:.1f}" height="{(h - Bm) - Y(v):.1f}" fill="{color}" rx="3"><title>{esc(sname)} — {esc(label)}: {fmt.format(v)}</title></rect>')
            o.append(f'<text class="lbl" x="{x + (bw - 4) / 2:.1f}" y="{Y(v) - 5:.1f}" text-anchor="middle">{fmt.format(v)}</text>')
            if sname not in [s for s, _ in seen]:
                seen.append((sname, color))
        o.append(f'<text class="lbl" x="{L + gi * gw + gw / 2:.1f}" y="{h - Bm + 18}" text-anchor="middle">{esc(label)}</text>')
    lx = w - R - 10
    for sname, color in reversed(seen):
        tw = 7 * len(sname) + 24
        lx -= tw
        o.append(f'<rect x="{lx}" y="{T - 2}" width="12" height="12" fill="{color}" rx="2"/><text x="{lx + 16}" y="{T + 8}" class="lbl">{esc(sname)}</text>')
    o.append("</svg>")
    return "".join(o)


loss_x = [r["loss_pct"] for r in A["SPRINT"]]
charts = {}
charts["a_mean"] = svg_line("Experiment A — average input delivery latency (RTT 80 ms)", "network packet loss (%)", "key press → server has it (ms)", [
    {"name": "TCP baseline", "x": loss_x, "y": [r["input_delivery_mean_ms"] for r in A["TCP baseline"]], "color": RED},
    {"name": "SPRINT (no redundancy, K=1)", "x": loss_x, "y": [r["input_delivery_mean_ms"] for r in A["SPRINT (no redundancy, K=1)"]], "color": AMBER, "dash": True},
    {"name": "SPRINT", "x": loss_x, "y": [r["input_delivery_mean_ms"] for r in A["SPRINT"]], "color": TEAL}])
charts["a_p99"] = svg_line("Experiment A — worst-case (p99) input delivery latency", "network packet loss (%)", "ms", [
    {"name": "TCP baseline", "x": loss_x, "y": [r["input_delivery_p99_ms"] for r in A["TCP baseline"]], "color": RED},
    {"name": "SPRINT (no redundancy, K=1)", "x": loss_x, "y": [r["input_delivery_p99_ms"] for r in A["SPRINT (no redundancy, K=1)"]], "color": AMBER, "dash": True},
    {"name": "SPRINT", "x": loss_x, "y": [r["input_delivery_p99_ms"] for r in A["SPRINT"]], "color": TEAL}])
charts["a_loss"] = svg_line("Experiment A — inputs lost for good", "network packet loss (%)", "inputs the server never received (%)", [
    {"name": "network loss (reference)", "x": loss_x, "y": loss_x, "color": GREY, "dash": True, "width": 1.5, "nopts": True},
    {"name": "SPRINT (no redundancy, K=1)", "x": loss_x, "y": [r["effective_input_loss_pct"] for r in A["SPRINT (no redundancy, K=1)"]], "color": AMBER, "dash": True},
    {"name": "TCP baseline", "x": loss_x, "y": [r["effective_input_loss_pct"] for r in A["TCP baseline"]], "color": RED},
    {"name": "SPRINT (adaptive K)", "x": loss_x, "y": [r["effective_input_loss_pct"] for r in A["SPRINT"]], "color": TEAL}])
charts["a_state"] = svg_line("Experiment A — how stale is the world the player sees? (p99)", "network packet loss (%)", "server → client state latency (ms)", [
    {"name": "TCP baseline p99", "x": loss_x, "y": [r["state_latency_p99_ms"] for r in A["TCP baseline"]], "color": RED},
    {"name": "TCP baseline mean", "x": loss_x, "y": [r["state_latency_mean_ms"] for r in A["TCP baseline"]], "color": RED, "dash": True, "width": 1.5, "nopts": True},
    {"name": "SPRINT p99", "x": loss_x, "y": [r["state_latency_p99_ms"] for r in A["SPRINT"]], "color": TEAL},
    {"name": "SPRINT mean", "x": loss_x, "y": [r["state_latency_mean_ms"] for r in A["SPRINT"]], "color": TEAL, "dash": True, "width": 1.5, "nopts": True}])
charts["a_vis"] = svg_line("Experiment A — the lag the player feels (key press → own character moves, mean)", "network packet loss (%)", "ms", [
    {"name": "TCP baseline", "x": loss_x, "y": [r["visual_response_mean_ms"] for r in A["TCP baseline"]], "color": RED},
    {"name": "SPRINT (prediction)", "x": loss_x, "y": [r["visual_response_mean_ms"] for r in A["SPRINT"]], "color": TEAL}])
rtt_x = [r["rtt_ms"] for r in B["SPRINT"]]
charts["b_vis"] = svg_line("Experiment B — felt lag vs round-trip time (2 % loss)", "network round-trip time (ms)", "key press → own character moves (ms)", [
    {"name": "= RTT (reference)", "x": rtt_x, "y": rtt_x, "color": GREY, "dash": True, "width": 1.5, "nopts": True},
    {"name": "TCP baseline", "x": rtt_x, "y": [r["visual_response_mean_ms"] for r in B["TCP baseline"]], "color": RED},
    {"name": "SPRINT", "x": rtt_x, "y": [r["visual_response_mean_ms"] for r in B["SPRINT"]], "color": TEAL}])
charts["b_p99"] = svg_line("Experiment B — worst-case input delivery vs RTT (2 % loss)", "network round-trip time (ms)", "p99 key press → server (ms)", [
    {"name": "TCP baseline", "x": rtt_x, "y": [r["input_delivery_p99_ms"] for r in B["TCP baseline"]], "color": RED},
    {"name": "SPRINT", "x": rtt_x, "y": [r["input_delivery_p99_ms"] for r in B["SPRINT"]], "color": TEAL}])
t0, s0 = A["TCP baseline"][0], A["SPRINT"][0]
charts["bw"] = svg_bars("Bandwidth per player incl. IP/UDP/TCP headers (kbit/s)", "kbit/s", [
    ("TCP baseline", [("client → server", t0["up_kbps_per_client"], NAVY), ("server → client", t0["down_kbps_per_client"], TEAL)]),
    ("SPRINT", [("client → server", s0["up_kbps_per_client"], NAVY), ("server → client", s0["down_kbps_per_client"], TEAL)])])
charts["payload"] = svg_bars("Average packet payload (bytes)", "bytes", [
    ("TCP baseline", [("client → server", t0["avg_up_packet_bytes"], NAVY), ("server → client", t0["avg_down_packet_bytes"], TEAL)]),
    ("SPRINT", [("client → server", s0["avg_up_packet_bytes"], NAVY), ("server → client", s0["avg_down_packet_bytes"], TEAL)])], fmt="{:.0f}")
charts["c_loss"] = svg_line("Experiment C — real loss vs the client's own estimate", "time (s)", "packet loss (%)", [
    {"name": "real network loss", "x": tl_t, "y": tl_true, "color": RED, "nopts": True, "width": 2},
    {"name": "client's estimate", "x": tl_t, "y": tl_est, "color": NAVY, "nopts": True, "width": 1.5}], xticks=[0, 4, 8, 12, 16, 20, 24], ylim=25)
charts["c_k"] = svg_line("Experiment C — K chosen by the client over time", "time (s)", "K (inputs repeated per packet)", [
    {"name": "K", "x": tl_t, "y": tl_k, "color": TEAL, "nopts": True, "width": 3}], xticks=[0, 4, 8, 12, 16, 20, 24], ylim=8)
E = {(r["protocol"], int(r["n_clients"])): r for r in rows if r["experiment"] == "E_scale"}
en = sorted({n for _, n in E})
charts["e_bw"] = svg_line("Experiment E — server → client bandwidth per player", "players on the server", "kbit/s per player", [
    {"name": "TCP baseline", "x": en, "y": [E[("TCP baseline", n)]["down_kbps_per_client"] for n in en], "color": RED},
    {"name": "SPRINT", "x": en, "y": [E[("SPRINT", n)]["down_kbps_per_client"] for n in en], "color": TEAL}], xticks=en)
charts["e_pkt"] = svg_line("Experiment E — average server → client packet size", "players on the server", "bytes", [
    {"name": "TCP baseline (JSON full state)", "x": en, "y": [E[("TCP baseline", n)]["avg_down_packet_bytes"] for n in en], "color": RED},
    {"name": "SPRINT (delta snapshot)", "x": en, "y": [E[("SPRINT", n)]["avg_down_packet_bytes"] for n in en], "color": TEAL}], xticks=en)
dp = ["TCP baseline", "SPRINT (rate rule only)", "SPRINT"]
dl = {"TCP baseline": "TCP baseline", "SPRINT (rate rule only)": "SPRINT rate rule only", "SPRINT": "SPRINT rate + burst rule"}
dc = {"TCP baseline": RED, "SPRINT (rate rule only)": AMBER, "SPRINT": TEAL}
charts["d_p99"] = svg_bars("Experiment D — bursty loss: input delivery p99 (ms)", "ms", [(dl[p], [(dl[p], D[p]["input_delivery_p99_ms"], dc[p])]) for p in dp], w=420, h=330)
charts["d_state"] = svg_bars("Experiment D — state freshness p99 (ms)", "ms", [(dl[p], [(dl[p], D[p]["state_latency_p99_ms"], dc[p])]) for p in dp], w=420, h=330)
charts["d_lost"] = svg_bars("Experiment D — inputs lost for good (%)", "%", [(dl[p], [(dl[p], D[p]["effective_input_loss_pct"], dc[p])]) for p in dp], w=420, h=330, fmt="{:.2f}")

# ------------------------------------------------------------------ tables
cols = [("loss_pct", "loss %"), ("rtt_ms", "RTT ms"), ("input_delivery_mean_ms", "input mean ms"), ("input_delivery_p99_ms", "input p99 ms"),
        ("visual_response_mean_ms", "felt lag ms"), ("state_latency_p99_ms", "state p99 ms"), ("effective_input_loss_pct", "inputs lost %"),
        ("up_kbps_per_client", "up kbit/s"), ("down_kbps_per_client", "down kbit/s"), ("avg_down_packet_bytes", "avg down B"),
        ("avg_correction_units", "correction u"), ("undecodable_snapshots", "undecodable"), ("final_K", "final K")]
full_rows = []
for r in sorted(rows, key=lambda r: (r["experiment"], r["loss_pct"], r["rtt_ms"], r["protocol"])):
    cls = "good" if r["protocol"] == "SPRINT" else ""
    tds = "".join(f"<td>{(f'{r[c]:.2f}' if isinstance(r[c], float) else esc(str(r[c])))}</td>" for c, _ in cols)
    full_rows.append(f"<tr><td>{esc(r['experiment'])}</td><td class='{cls}'>{esc(r['protocol'])}</td>{tds}</tr>")
full_table = ("<div class='tablewrap' style='max-height:480px;overflow:auto'><table><thead><tr><th>experiment</th><th>protocol</th>" +
              "".join(f"<th>{h}</th>" for _, h in cols) + "</tr></thead><tbody>" + "".join(full_rows) + "</tbody></table></div>")

a5t, a5s = A["TCP baseline"][3], A["SPRINT"][3]
a20t, a20s = A["TCP baseline"][5], A["SPRINT"][5]
k1_20 = A["SPRINT (no redundancy, K=1)"][5]
b250t, b250s = B["TCP baseline"][-1], B["SPRINT"][-1]
summary = [
    ("Input delivery p99, clean network", f"{t0['input_delivery_p99_ms']:.1f} ms", f"{s0['input_delivery_p99_ms']:.1f} ms", "identical — the comparison is fair"),
    ("Input delivery mean / p99 at 5 % loss", f"{a5t['input_delivery_mean_ms']:.1f} / {a5t['input_delivery_p99_ms']:.1f} ms", f"{a5s['input_delivery_mean_ms']:.1f} / {a5s['input_delivery_p99_ms']:.1f} ms", "2.9× lower worst case"),
    ("Input delivery mean / p99 at 20 % loss", f"{a20t['input_delivery_mean_ms']:.1f} / {a20t['input_delivery_p99_ms']:.1f} ms", f"{a20s['input_delivery_mean_ms']:.1f} / {a20s['input_delivery_p99_ms']:.1f} ms", "2.6× lower mean"),
    ("Inputs lost for good at 20 % loss", f"{a20t['effective_input_loss_pct']:.2f} %", f"{a20s['effective_input_loss_pct']:.2f} %", f"{k1_20['effective_input_loss_pct']:.1f} % without redundancy"),
    ("Key press → own character moves (mean)", f"{t0['visual_response_mean_ms']:.0f} → {a20t['visual_response_mean_ms']:.0f} ms (0 → 20 % loss)", "0 ms", "prediction"),
    ("World-state freshness p99 at ≥ 1 % loss", f"{A['TCP baseline'][1]['state_latency_p99_ms']:.0f} – {a20t['state_latency_p99_ms']:.0f} ms", f"≈ {a5s['state_latency_p99_ms']:.0f} ms", "no head-of-line blocking"),
    ("Felt lag at 250 ms RTT (Exp. B)", f"{b250t['visual_response_mean_ms']:.0f} ms", f"{b250s['visual_response_mean_ms']:.0f} ms", f"p99 input delivery {b250t['input_delivery_p99_ms']:.0f} vs {b250s['input_delivery_p99_ms']:.0f} ms"),
    ("Bandwidth server → client per player", f"{t0['down_kbps_per_client']:.0f} kbit/s", f"{s0['down_kbps_per_client']:.0f} kbit/s", f"{t0['down_kbps_per_client'] / s0['down_kbps_per_client']:.1f}× less"),
    ("Average server → client payload", f"{t0['avg_down_packet_bytes']:.0f} bytes", f"{s0['avg_down_packet_bytes']:.0f} bytes", "delta snapshots"),
    ("Bursty 5 % loss (18 s): inputs lost / input p99", f"{D['TCP baseline']['effective_input_loss_pct']:.2f} % / {D['TCP baseline']['input_delivery_p99_ms']:.0f} ms",
     f"{D['SPRINT']['effective_input_loss_pct']:.2f} % / {D['SPRINT']['input_delivery_p99_ms']:.0f} ms", f"rate rule alone: {D['SPRINT (rate rule only)']['effective_input_loss_pct']:.2f} % / {D['SPRINT (rate rule only)']['input_delivery_p99_ms']:.0f} ms"),
    ("Undecodable snapshots, all runs", "—", "0", "ack-driven baselines"),
]
summary_table = "<div class='tablewrap'><table><thead><tr><th>Metric (RTT 80 ms unless stated)</th><th>TCP + JSON baseline</th><th>SPRINT</th><th>Note</th></tr></thead><tbody>" + "".join(
    f"<tr><td>{esc(m)}</td><td class='bad'>{esc(a)}</td><td class='good'>{esc(b)}</td><td class='small'>{esc(n)}</td></tr>" for m, a, b, n in summary) + "</tbody></table></div>"

# ------------------------------------------------------------------ code
SRC = [("sprint/packet.py", "python"), ("sprint/reliability.py", "python"), ("sprint/snapshot.py", "python"), ("sprint/game.py", "python"),
       ("sprint/server.py", "python"), ("sprint/client.py", "python"), ("sprint/netem.py", "python"), ("sprint/metrics.py", "python"),
       ("baseline/tcp_server.py", "python"), ("baseline/tcp_client.py", "python"),
       ("testbed/benchmark.py", "python"), ("testbed/plot_results.py", "python"),
       ("demo/run_live.py", "python"), ("demo/gui_client.py", "python"), ("demo/render.py", "python"), ("demo/side_by_side.py", "python"),
       ("tools/decode.py", "python"), ("tools/sprint_dissector.lua", "lua"), ("tools/linux_netem.sh", "bash"),
       ("tests/test_protocol.py", "python"), ("docs/PROTOCOL_SPEC.md", "markdown"), ("README.md", "markdown"), ("requirements.txt", "plaintext")]
file_buttons, file_srcs, total_lines = [], [], 0
groups = {}
for i, (path, lang) in enumerate(SRC):
    text = read(f"{ROOT}/{path}")
    assert "</script" not in text.lower(), path
    n = text.count("\n")
    total_lines += n
    groups.setdefault(path.split("/")[0] if "/" in path else "root", []).append(f'<button data-id="{i}" data-lang="{lang}">{esc(path)}</button>')
    file_srcs.append(f'<script type="text/plain" id="src-{i}">{text}</script>')
file_list = "".join(f"<h4>{esc(g)}</h4>" + "".join(btns) for g, btns in groups.items())

tests_out = subprocess.run([sys.executable, "-m", "unittest", "-v", "tests.test_protocol"], cwd=ROOT, capture_output=True, text=True)
tests_text = (tests_out.stderr or tests_out.stdout).strip()
trace_text = read(f"{ROOT}/results/live_trace.txt").strip()

IMG = {k: b64(v) for k, v in {
    "arch": f"{ASSETS}/architecture.png", "header": f"{ASSETS}/header.png", "budget": f"{ASSETS}/latency_budget.png", "kfig": f"{ASSETS}/adaptive_k.png",
    "cin": f"{ASSETS}/console_input.png", "cdelta": f"{ASSETS}/console_delta.png", "clive": f"{ASSETS}/console_live.png",
    "fig1": f"{ROOT}/results/fig1_input_latency_vs_loss.png", "fig2": f"{ROOT}/results/fig2_effective_input_loss.png", "fig3": f"{ROOT}/results/fig3_state_latency_vs_loss.png",
    "fig4": f"{ROOT}/results/fig4_visual_response_vs_rtt.png", "fig5": f"{ROOT}/results/fig5_bandwidth.png", "fig6": f"{ROOT}/results/fig6_adaptation_timeline.png",
    "fig7": f"{ROOT}/results/fig7_bursty_loss.png", "fig8": f"{ROOT}/results/fig8_scalability.png", "gui": f"{ROOT}/results/frames/gui_006.png", "sbs1": f"{ASSETS}/sbs_00.64s.png", "sbs2": f"{ASSETS}/sbs_02.04s.png",
}.items()}

# ------------------------------------------------------------------ page
def fig(key, caption, maxw=None):
    style = f' style="max-width:{maxw}px"' if maxw else ""
    return f'<figure class="figure"><img src="{IMG[key]}" alt="{esc(caption)}"{style} loading="lazy"><figcaption>{caption}</figcaption></figure>'


glossary = [("Protocol", "An agreed set of rules for how two programs talk: what each byte means and when to send what."),
            ("Latency", "The delay between cause and effect over the network, in milliseconds."), ("Round-trip time (RTT)", "Time for a message to reach the other side and an answer to come back."),
            ("Jitter", "Variation in delay from one packet to the next."), ("Packet loss", "The share of packets that never arrive."),
            ("TCP", "The internet's reliable, in-order delivery service. Re-sends lost data and holds everything behind it meanwhile."),
            ("UDP", "The internet's bare delivery service: fast, no guarantees, no waiting."), ("Head-of-line blocking", "The stall when one lost packet holds back all the packets behind it."),
            ("Ack / ack bitfield", "A receipt for packet N, plus 32 flags giving receipts for the 32 packets before it."),
            ("Tick", "One step of the game clock; SPRINT runs 60 ticks per second."), ("Snapshot / delta / baseline", "The server's description of the world at one tick; only the difference from an earlier snapshot; that earlier snapshot."),
            ("Redundancy K", "Repeating each input in K consecutive packets so a single loss does not lose it."), ("Prediction", "The client moving the player's own character before the server confirms it."),
            ("Reconciliation", "Replacing the predicted position with the server's and replaying unconfirmed inputs."), ("Interpolation", "Drawing other players slightly in the past, sliding smoothly between two snapshots."),
            ("p99", "The value that 99 % of measurements stay under — the worst 1 % experience."), ("Gilbert–Elliott channel", "A two-state loss model (good/bad) that produces bursts of consecutive losses."),
            ("NetEm", "Network emulator: software that adds delay, jitter and loss to test how a program copes."), ("Wireshark / dissector", "A packet-capture tool; a dissector is a plug-in that labels each field of a protocol.")]
qa = [("Why UDP and not TCP?", "TCP delivers everything in order, so one lost packet stalls all the newer ones behind it. A game wants the newest state, not a complete history. UDP lets each packet stand alone; SPRINT adds back only the reliability that events need."),
      ("How do you know a packet arrived without ACK packets?", "Every packet carries a receipt for the last 33 packets from the other side (ack + 32-bit bitfield). Nothing extra is ever sent."),
      ("What exactly is new?", "K is not fixed: it is recalculated from the measured loss rate (p^K ≤ 10⁻⁴) and burst length (P(burst outlasts K) ≤ 10⁻²). Delta snapshots are always relative to the newest snapshot the client has confirmed, and the client confirms only what it decoded. Both use the free receipt information."),
      ("Isn't repeating inputs wasteful?", "One byte per repeated input. At 5 % loss K = 4 adds 3 bytes to a 17-byte packet; SPRINT's uplink is still lower than the baseline's (22 vs 33 kbit/s). At 0–1 % loss K drops to 2."),
      ("How does the client measure loss and bursts?", "Packets that fall out of the peer's 33-packet ack window unacknowledged are counted as lost (rate = lost share of the last 100). Consecutive lost sequence numbers form a run; the longest run and the mean run over the last 40 losses drive the burst rule."),
      ("What if prediction is wrong?", "The client resets its character to the server's position at last_processed and replays every newer input. Client and server run the same integer code, so the correction was 0.0 units in every run; it is non-zero only when another player pushes you or an input is lost for good."),
      ("Why 60 inputs and 30 snapshots per second?", "60 Hz matches a typical screen refresh so each frame carries one input; 30 Hz snapshots halve the server's bandwidth and interpolation hides the gap."),
      ("Is the comparison fair?", "Same game rules, tick rates, bots, machine and emulated network. On a clean network both deliver inputs in 48 ms at p99. The TCP loss model is deliberately optimistic for TCP."),
      ("What are the limits?", "Loss bursts longer than 12 packets (200 ms outages) still lose inputs (0.24 % at 5 % bursty loss). No encryption or connection cookies yet. Evaluation is emulated on one machine so far."),
      ("Which standards and prior work does it build on?", "RFC 6298 (RTT smoothing), RFC 1982 (serial arithmetic), RFC 768/9293 (UDP/TCP), Gaffer On Games (ack bitfields), Gabriel Gambetta (prediction and reconciliation), Valve's Source engine networking (interpolation, lag compensation).")]

refs = [("RFC 768 — User Datagram Protocol", "https://www.rfc-editor.org/rfc/rfc768"), ("RFC 9293 — Transmission Control Protocol", "https://www.rfc-editor.org/rfc/rfc9293"),
        ("RFC 6298 — Computing TCP's Retransmission Timer (SRTT / RTTVAR used for SPRINT's RTT estimate)", "https://www.rfc-editor.org/rfc/rfc6298"),
        ("RFC 1982 — Serial Number Arithmetic (sequence comparison)", "https://www.rfc-editor.org/rfc/rfc1982"),
        ("Glenn Fiedler, Gaffer On Games — Reliability and Congestion Avoidance over UDP (ack bitfields)", "https://gafferongames.com/post/reliability_ordering_and_congestion_avoidance_over_udp/"),
        ("Gabriel Gambetta — Fast-Paced Multiplayer: client-side prediction and server reconciliation", "https://www.gabrielgambetta.com/client-server-game-architecture.html"),
        ("Valve Developer Community — Source Multiplayer Networking (interpolation, lag compensation)", "https://developer.valvesoftware.com/wiki/Source_Multiplayer_Networking"),
        ("Linux tc-netem — network emulation", "https://man7.org/linux/man-pages/man8/tc-netem.8.html"),
        ("Wireshark Lua dissector API", "https://www.wireshark.org/docs/wsdg_html_chunked/wsluarm.html")]

page = ["<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width, initial-scale=1, viewport-fit=cover'>",
        "<title>SPRINT — a game protocol that reduces latency · Harvi Bhavin Patel 24BCE2557 · BCSE308P</title>",
        "<meta name='description' content='SPRINT: Selective-reliability, Prediction-enabled, Redundant-Input Network Transport. Design, implementation, evaluation and Review material for BCSE308P Computer Networks Lab, VIT.'>",
        "<link rel='preconnect' href='https://fonts.googleapis.com'><link rel='stylesheet' href='https://fonts.googleapis.com/css2?family=Inter:wght@400;600;800&family=JetBrains+Mono:wght@400;600&display=swap'>",
        "<style>", read(f"{SITE}/style.css"), "</style></head><body>"]
add = page.append

NAV = [("hero", "Overview"), ("problem", "Problem"), ("design", "Design"), ("packet", "Packet"), ("lab", "Live lab"), ("interactive", "Try it"), ("implementation", "Implementation"),
       ("testing", "Testing"), ("results", "Results"), ("demo", "Demo"), ("everyone", "For everyone"), ("deliverables", "Deliverables"), ("reviews", "Review 1 & 2"), ("faq", "Q&A"), ("glossary", "Glossary"), ("refs", "References")]
add("<nav class='nav'><div class='in'><a class='brand' href='#hero'>SPRINT</a><div class='links'>" + "".join(f"<a href='#{i}'>{n}</a>" for i, n in NAV) + "</div><button id='themeBtn' title='toggle dark / light'>◐</button></div></nav><div id='progress'></div>")

# ---- hero
add(f"""<header id='hero' class='hero'><canvas id='heroCanvas'></canvas><div class='wrap'>
<div class='kicker'>BCSE308P Computer Networks Lab · Review 1 &amp; 2 · VIT Vellore · SCOPE</div>
<h1>SPRINT: a game network protocol that reduces latency</h1>
<p class='tag'><b>S</b>elective-reliability · <b>P</b>rediction-enabled · <b>R</b>edundant-<b>I</b>nput · <b>N</b>etwork <b>T</b>ransport — an application-layer protocol over UDP, designed, implemented from scratch in Python, and measured against a conventional TCP + JSON design under controlled loss, delay and jitter.</p>
<div class='stats'>
<div class='stat pulse'><b>0 ms</b><span>felt lag for the player's own moves at every RTT and loss rate (client-side prediction)</span></div>
<div class='stat'><b>0 %</b><span>inputs lost for good at 20 % random packet loss ({k1_20['effective_input_loss_pct']:.0f} % without the redundancy rule)</span></div>
<div class='stat'><b data-count='{t0['down_kbps_per_client'] / s0['down_kbps_per_client']:.1f}' data-suffix='×'>0×</b><span>less server → client bandwidth ({t0['down_kbps_per_client']:.0f} → {s0['down_kbps_per_client']:.0f} kbit/s per player) thanks to delta snapshots</span></div>
<div class='stat'><b data-count='10' data-suffix='×'>0×</b><span>fewer inputs lost under bursty loss with the burst rule ({D['SPRINT (rate rule only)']['effective_input_loss_pct']:.2f} % → {D['SPRINT']['effective_input_loss_pct']:.2f} %)</span></div>
<div class='stat'><b data-count='7' data-suffix='×'>0×</b><span>slower bandwidth growth than TCP + JSON as players are added (2 → 16 players, Experiment E)</span></div>
<div class='stat'><b data-count='{total_lines}'>0</b><span>lines of code, spec and docs · 16/16 unit tests passing · every number reproducible with one command</span></div>
</div>
<div class='meta'><b>Harvi Bhavin Patel</b> · Reg. No. 24BCE2557 · B.Tech CSE · Faculty: Sudarshan Nandy (SCOPE) · Slot L7+L8 · SJT622 · Topic: <i>“Design a protocol for the game which reduces the latency.”</i></div>
</div></header>""")

# ---- problem
add(f"""<section id='problem'><div class='wrap'>
<div class='kicker'>1 · The problem</div><h2>Why online games lag, and why TCP makes it worse</h2>
<p class='lead'>Lag is the gap between pressing a key and seeing the result. Three properties of the network create it, and the conventional way of writing a multiplayer game amplifies all three.</p>
<div class='grid g3'>
<div class='card red'><h3>Latency</h3><p>A packet needs time to travel, and a key press must go to the server <i>and</i> the answer must come back. 20–80 ms round trip in the same region; 200 ms+ across continents.</p></div>
<div class='card red'><h3>Packet loss</h3><p>Some packets never arrive: Wi-Fi interference, overloaded links. 0–2 % on a good link, 5–20 % on bad Wi-Fi or mobile, often in <b>bursts</b>.</p></div>
<div class='card red'><h3>Jitter</h3><p>The delay is not constant, so packets arrive early or late and movement looks jerky unless the receiver smooths it.</p></div>
</div>
<div class='grid g2' style='margin-top:18px'>
<div class='card navy'><h3>The conventional design: TCP + JSON, full state, no prediction</h3>
<p>TCP is the internet's “everything, in order” service, built for web pages and files. If one packet is lost, TCP holds back every later packet until the lost one has been re-sent — at least one more round trip. In a game those held-back packets contain <i>newer</i> positions, so the player stares at a frozen frame and then everything jumps (<b>head-of-line blocking</b>).</p>
<p>Sending the whole world as JSON text thirty times a second makes every packet heavy: about {t0['avg_down_packet_bytes']:.0f} bytes in our baseline against {s0['avg_down_packet_bytes']:.0f} for SPRINT. And with no prediction, the player's own character does not move until a full round trip has passed.</p>
<div class='callout'>Measured: the baseline shows a player's own move <b>{t0['visual_response_mean_ms']:.0f} ms</b> after the key press on a clean 80 ms link and <b>{a20t['visual_response_mean_ms']:.0f} ms</b> when 20 % of packets are lost.</div></div>
{fig('budget', 'What the player waits for after pressing a key: the conventional path versus SPRINT (one-way delay 40 ms as the example).')}
</div>
<h3>Objectives</h3>
<ul class='check'><li>Design an application-layer game protocol over UDP that minimises the latency a player feels.</li><li>Keep inputs from being lost without waiting for retransmissions, even on a lossy or bursty link.</li><li>Cut bandwidth so packets stay small and cheap.</li><li>Prove it: implement the protocol, a game on top of it and a TCP baseline of the same game, and measure both under controlled loss, delay and jitter.</li></ul>
</div></section>""")

# ---- design
add(f"""<section id='design'><div class='wrap'>
<div class='kicker'>2 · The design</div><h2>Five ideas, one protocol</h2>
<p class='lead'>SPRINT sends small binary packets over UDP — the internet's “postcard” service: no queue, no waiting, no guarantees — and then adds back exactly the guarantees a game needs. Ideas 2 and 3 are the new contributions.</p>
<div class='grid g2'>
<div class='card teal'><h3>1 · Tiny header with built-in receipts</h3><p>Every packet is 12 bytes of header and carries a receipt for the last 33 packets from the other side (ack + 32-bit bitfield). No ACK packets, no handshake, no head-of-line blocking. RTT (RFC 6298 smoothing), loss rate and burst length are all measured from these receipts for free.</p></div>
<div class='card teal'><h3>2 · Loss-adaptive, burst-aware repeated inputs <span class='badge new'>new</span></h3><p>Every INPUT packet repeats the player's last <b>K</b> key presses. K is recalculated live: from the loss rate so that p<sup>K</sup> ≤ 10⁻⁴, and from the measured burst length so that fewer than one burst in a hundred outlasts the copies. A lost packet is repaired by the <i>next</i> packet, ~16 ms later, instead of by a retransmission one round trip later.</p></div>
<div class='card teal'><h3>3 · Delta snapshots against confirmed state <span class='badge new'>new</span></h3><p>The server keeps 256 ticks of history and sends only what changed since the newest snapshot the client has <i>acknowledged</i> — and a client acknowledges a snapshot only after decoding it. Packets shrink from ~{t0['avg_down_packet_bytes']:.0f} to ~{s0['avg_down_packet_bytes']:.0f} bytes and a lost snapshot can never make the next one unreadable (0 undecodable snapshots in every run).</p></div>
<div class='card teal'><h3>4 · Selective reliability</h3><p>Only events that must not be missed — joins, leaves, orb pick-ups — are attached to packets again and again until a receipt proves they arrived, and are delivered in order exactly once. Positions are plain postcards: a newer one makes the old one worthless.</p></div>
<div class='card teal'><h3>5 · Client-side prediction + reconciliation</h3><p>The player's own character moves the same frame the key is pressed. When the server's snapshot arrives the client restarts from the server's position at <code>last_processed_input</code> and replays every newer input; if prediction was right the result is identical. Other players are interpolated ~66 ms in the past so they glide instead of teleporting.</p></div>
<div class='card navy'><h3>Versus existing practice</h3><p>Quake/Source-style netcode, ENet and GGPO use a fixed redundancy count or full retransmission. SPRINT tunes K per client from live measurements to stated residual-loss targets, and ties both K and the delta baseline to the same free acknowledgement information.</p></div>
</div>
<h3>Architecture</h3>
{fig('arch', 'Client and server loops and the two packet flows. The emulator sits between them and adds delay, jitter and random or bursty loss.')}
<h3>The wire, always on</h3>
<div class='card'><svg class='livewire' viewBox='0 0 900 150' xmlns='http://www.w3.org/2000/svg' role='img' aria-label='animated packet flow'>
<rect x='20' y='30' width='150' height='90' rx='12' fill='#1abc9c'/><text x='95' y='68' text-anchor='middle' fill='#fff' font-weight='700'>PLAYER</text><text x='95' y='90' text-anchor='middle' fill='#fff' font-size='11'>predicts · sends K inputs</text>
<rect x='730' y='30' width='150' height='90' rx='12' fill='#2c3e50'/><text x='805' y='68' text-anchor='middle' fill='#fff' font-weight='700'>SERVER</text><text x='805' y='90' text-anchor='middle' fill='#fff' font-size='11'>authoritative · deltas</text>
<path id='pUp' d='M175 55 L725 55' stroke='#7f8c8d' stroke-width='2' stroke-dasharray='6 6'/><path id='pDn' d='M725 100 L175 100' stroke='#7f8c8d' stroke-width='2' stroke-dasharray='6 6'/>
<text class='lbl' x='450' y='44' text-anchor='middle'>INPUT · 60 per second · 12 B header + last K inputs + ack bitfield</text>
<text class='lbl' x='450' y='128' text-anchor='middle'>SNAPSHOT · 30 per second · delta vs the last acknowledged baseline + reliable events</text>
<g>{"".join(f"<circle r='6' fill='#1abc9c'><animateMotion dur='1.6s' begin='{i * 0.2:.1f}s' repeatCount='indefinite'><mpath href='#pUp'/></animateMotion></circle>" for i in range(8))}</g>
<g>{"".join(f"<circle r='6' fill='#a78bfa'><animateMotion dur='1.6s' begin='{i * 0.4:.1f}s' repeatCount='indefinite'><mpath href='#pDn'/></animateMotion></circle>" for i in range(4))}</g>
<circle r='7' fill='none' stroke='#e74c3c' stroke-width='2'><animateMotion dur='1.6s' begin='0.9s' repeatCount='indefinite' keyPoints='0;0.45;0.45' keyTimes='0;0.45;1' calcMode='linear'><mpath href='#pUp'/></animateMotion><animate attributeName='opacity' values='1;1;0;0' keyTimes='0;0.44;0.46;1' dur='1.6s' begin='0.9s' repeatCount='indefinite'/></circle>
</svg><p class='small' style='margin:8px 0 0'>Teal dots are INPUT packets, violet dots are delta SNAPSHOTs; the hollow red dot is a packet that dies on the way — the next teal packet already carries its input, so nothing is retransmitted.</p></div>
<h3>One exchange, step by step</h3>
<div class='grid g2'><div class='card'>{svg_sequence()}</div><div class='card'>{svg_states()}</div></div>
<h3>The redundancy rule</h3>
<div class='grid g2'><div class='card'><p>Let <i>p</i> be the measured loss rate, <i>R</i> the longest run of consecutively lost packets and <i>L</i> the mean run length among the last 40 losses:</p>
<pre>K_rate  = ceil( ln(1e-4) / ln(p) )                      p^K ≤ 1e-4
K_burst = max( R + 1, ceil( ln(1e-2) / ln((L-1)/L) ) )   P(burst outlasts K) ≤ 1e-2
          (K_burst = 0 when L ≤ 1.05: isolated losses)
K       = clamp( max(K_rate, K_burst), 2, 12 )           K = 4 until 50 packets measured</pre>
<div class='tablewrap'><table><thead><tr><th>measured loss (isolated)</th><th>0–1 %</th><th>2 %</th><th>5 %</th><th>10 %</th><th>20 %</th><th>30 %</th><th>≥ 46 %</th></tr></thead><tbody><tr><td>K_rate</td><td>2</td><td>3</td><td>4</td><td>4</td><td>6</td><td>8</td><td>12</td></tr></tbody></table></div>
<div class='tablewrap' style='margin-top:10px'><table><thead><tr><th>mean burst length L</th><th>1.0</th><th>1.25</th><th>1.5</th><th>2</th><th>3</th></tr></thead><tbody><tr><td>K_burst</td><td>0</td><td>3</td><td>5</td><td>7</td><td>12</td></tr></tbody></table></div>
<p class='small' style='margin-top:10px'>Cost: K − 1 extra bytes per packet, spent only when the measurements call for them. Try different networks in the calculator below.</p></div>
{fig('kfig', 'K as a function of the measured loss rate, and the residual probability that an input is lost for good (dashed, log scale).')}</div>
</div></section>""")

# ---- packet
add(f"""<section id='packet'><div class='wrap'>
<div class='kicker'>3 · The wire format</div><h2>What is in the envelope</h2>
<p class='lead'>Every SPRINT packet, in both directions, starts with the same 12-byte header. All multi-byte fields are big-endian; sequence numbers use RFC 1982 serial arithmetic so they wrap safely.</p>
{fig('header', '12 bytes: magic, version/type, sequence, ack, 32-bit ack bitfield, tick.')}
<div class='grid g2'><div class='tablewrap'><table><thead><tr><th>Field</th><th>Size</th><th>Meaning</th></tr></thead><tbody>
<tr><td>Magic</td><td>1 B</td><td><code>0x53</code> ('S'). Anything else is silently dropped.</td></tr>
<tr><td>Version / type</td><td>1 B</td><td>High nibble = version (1). Low nibble: 0 CONNECT, 1 ACCEPT, 2 INPUT, 3 SNAPSHOT, 4 PING, 5 DISCONNECT, 6 EVENT.</td></tr>
<tr><td>Sequence</td><td>2 B</td><td>Sender's packet counter, wraps modulo 65 536.</td></tr>
<tr><td>Ack</td><td>2 B</td><td>Highest sequence received from the peer.</td></tr>
<tr><td>Ack bitfield</td><td>4 B</td><td>Bit i set ⇒ packet ack − 1 − i was also received.</td></tr>
<tr><td>Tick</td><td>2 B</td><td>Sender's game tick (server tick in SNAPSHOT, client tick in INPUT).</td></tr></tbody></table></div>
<div class='tablewrap'><table><thead><tr><th>Type</th><th>Direction</th><th>Body</th></tr></thead><tbody>
<tr><td>CONNECT</td><td>C → S</td><td><code>name_len(1) name</code></td></tr>
<tr><td>ACCEPT</td><td>S → C</td><td><code>player_id(1) tick_rate(1) snapshot_every(1) arena_w(2) arena_h(2)</code></td></tr>
<tr><td>INPUT</td><td>C → S</td><td><code>K(1) first_seq(2) buttons(1)×K</code> + reliable block. Buttons: 1 UP, 2 DOWN, 4 LEFT, 8 RIGHT, 16 DASH.</td></tr>
<tr><td>SNAPSHOT</td><td>S → C</td><td><code>last_processed(2) baseline_tick(2) n_players(1){{id mask [x][y][score][flags]}} n_removed(1){{id}} n_orbs(1){{id x y}}</code> + reliable block. <code>0xFFFF</code> = full snapshot.</td></tr>
<tr><td>PING / EVENT</td><td>both</td><td>reliable block only: <code>count(1) {{msg_id(2) len(1) data}}</code></td></tr>
<tr><td>DISCONNECT</td><td>both</td><td>none</td></tr></tbody></table></div></div>
<h3>Two real packets, decoded byte by byte</h3>
<div class='grid g2'>{fig('cdelta', 'A 28-byte delta snapshot captured from a live run: two players each moved one step, so only their new x coordinates were sent. The same state as JSON would be about 450 bytes.')}{fig('cin', 'A 20-byte INPUT packet with K = 4: the last four key presses travel together, so a single lost packet costs nothing.')}</div>
</div></section>""")


# ---- live lab
add("""<section id='lab' class='lab-section'><div class='wrap'>
<div class='kicker'>4 · Live laboratory</div><h2>Watch both protocols run — every packet, every ack, every prediction</h2>
<p class='lead'>This is not a video. Both games are simulated in your browser, tick by tick, with a JavaScript port of the exact mechanics in <code>sprint/*.py</code> and the TCP + JSON baseline: the same key presses go into both, over the same emulated network. Drag the sliders while it runs, switch to slow motion to follow a single packet, or take the keyboard and play yourself.</p>
<div class='widget'><div class='labctl'>
<div><label>Round-trip time: <b id='lRttV'></b></label><input type='range' id='lRtt' min='20' max='300' step='10' value='80'></div>
<div><label>Jitter: <b id='lJitV'></b></label><input type='range' id='lJit' min='0' max='30' step='1' value='3'></div>
<div><label>Packet loss: <b id='lLossV'></b></label><input type='range' id='lLoss' min='0' max='30' step='1' value='5'></div>
<div><label>Loss pattern</label><select id='lBurst'><option value='random'>random (isolated losses)</option><option value='burst'>bursty (bursts of ~3)</option></select></div>
<div><label>Speed</label><select id='lSpeed'><option value='1'>real time</option><option value='0.25'>slow motion ¼</option><option value='0.1'>slow motion ⅒</option></select></div>
<div><label>Input</label><select id='lInput'><option value='auto'>scripted moves (same for both)</option><option value='keys'>keyboard / on-screen pad</option></select></div>
<div><label>&nbsp;</label><button class='btn' id='lPlay'>⏸ Pause</button></div>
<div><label>&nbsp;</label><button class='btn alt' id='lReset'>↺ Reset</button></div>
</div>
<div id='lPresets'><span class='small' style='align-self:center'>presets:</span>
<button data-preset='40,2,0,random'>clean LAN</button><button data-preset='80,3,5,random'>home Wi-Fi, 5 % loss</button><button data-preset='80,3,20,random'>bad Wi-Fi, 20 % loss</button><button data-preset='250,8,2,random'>intercontinental, 250 ms</button><button data-preset='80,3,5,burst'>bursty interference</button><button data-preset='150,20,10,burst'>mobile, everything bad</button></div>
<div id='dpad'><button data-bit='0' style='visibility:hidden'></button><button data-bit='1'>↑</button><button data-bit='0' style='visibility:hidden'></button><button data-bit='4'>←</button><button data-bit='2'>↓</button><button data-bit='8'>→</button><button class='dash' data-bit='16'>DASH</button></div>
<div class='lab-legend'><span><i style='background:#1abc9c'></i>your player (SPRINT: predicted; TCP: server-confirmed)</span><span><i style='border:2px dashed #95a5a6;background:transparent'></i>server's last confirmed position</span><span><i style='background:#f1c40f'></i>orbs</span><span><i style='background:#e74c3c'></i>Bot A</span><span><i style='background:#a78bfa'></i>Bot B / snapshots</span><span><i style='background:#f39c12'></i>TCP retransmission</span><span style='color:var(--red)'>✕ lost packet</span> <span id='labClock'></span></div>
</div>
<div class='labgrid'>
<div class='labpanel tcp'><h3>TCP + JSON baseline <span>conventional design</span></h3><canvas id='labTcp' width='560' height='470'></canvas><div class='labhud' id='hudTcp'></div></div>
<div class='labpanel sprint'><h3>SPRINT <span>this project</span></h3><canvas id='labSprint' width='560' height='470'></canvas><div class='labhud' id='hudSprint'></div></div>
</div>
<div class='grid g2' style='margin-top:18px'>
<div class='widget'><h3 style='margin:0 0 8px'>The lag the player feels, live</h3><canvas id='labChart1' width='560' height='210' style='width:100%;height:auto'></canvas><p class='small' style='margin:8px 0 0'>Solid: key press → own character moves on screen (mean over the last 4 s). Faint: worst-case (p99) key press → server.</p></div>
<div class='widget'><h3 style='margin:0 0 8px'>Adaptation, live</h3><canvas id='labChart2' width='560' height='210' style='width:100%;height:auto'></canvas><p class='small' style='margin:8px 0 0'>K (right axis) follows the loss the client measures from ack bitfields (left axis, %). Amber: SPRINT inputs lost for good, %.</p></div>
</div>
<div class='grid g2' style='margin-top:18px'>
<div class='widget'><h3 style='margin:0 0 8px'>Live packet log (SPRINT, newest first)</h3><pre id='labLog'></pre></div>
<div class='widget'><h3 style='margin:0 0 8px'>Reliable events delivered to the player</h3><ul id='labEvents'></ul><div class='callout' style='margin-top:14px'>What to look for: drag loss to 20 % and watch K climb and the SPRINT “inputs lost” stay at 0 while TCP's felt lag balloons; pick the <b>bursty</b> pattern to see K jump to 8–12; switch to slow motion and follow one hollow-red packet dying while the next teal packet carries its input; press keys yourself and feel the difference between the two panels.</div></div>
</div>
</div></section>""")

# ---- interactive
add("""<section id='interactive'><div class='wrap'>
<div class='kicker'>5 · Try it</div><h2>Interactive: see the ideas work</h2>
<p class='lead'>Three small tools built into this page. They run entirely in your browser and use the same rules as the Python code.</p>
<div class='grid g2'>
<div class='widget'><h3>Latency timeline: TCP vs SPRINT</h3><p class='small'>One key press at t = 0. Watch how long each design takes before the player's own character moves, with and without a lost packet (same model as the benchmark's TCP emulation: a lost TCP packet stalls the stream for one RTT plus three packet intervals).</p>
<canvas id='anim' class='anim' width='760' height='320'></canvas>
<div class='row'><div><label>Round-trip time: <span id='aRttV'></span></label><input type='range' id='aRtt' min='20' max='300' step='10' value='80'></div>
<div><label>&nbsp;</label><label style='display:flex;gap:8px;align-items:center;margin:0'><input type='checkbox' id='aLoss'> lose the first input packet</label></div>
<div><label>&nbsp;</label><button class='btn' id='aPlay'>▶ Play</button></div></div>
<div class='out' id='animOut'></div></div>
<div class='widget'><h3>Redundancy calculator</h3><p class='small'>The exact rule from <code>sprint/client.py</code>. Move the sliders to see K, the residual chance of losing an input, and what it costs.</p>
<label>Measured packet loss: <b id='kLossV'></b></label><input type='range' id='kLoss' min='0' max='50' step='1' value='5'>
<label>Mean burst length L: <b id='kBurstV'></b></label><input type='range' id='kBurst' min='1' max='4' step='0.05' value='1'>
<label>Longest burst seen: <b id='kLongestV'></b></label><input type='range' id='kLongest' min='0' max='12' step='1' value='1'>
<div class='out'><div><b id='kOut'></b><small>K = inputs repeated per packet</small></div><div><b id='kRateOut'></b><small>K_rate (from loss rate)</small></div><div><b id='kBurstOut'></b><small>K_burst (from burst structure)</small></div>
<div><b id='kResid'></b><small>P(input lost) with random loss = p^K</small></div><div><b id='kBurstResid'></b><small>P(a burst outlasts K copies)</small></div><div><b id='kNoRed'></b><small>P(input lost) with no redundancy</small></div>
<div><b id='kBytes'></b><small>INPUT payload (12 B header + 3 + K)</small></div><div><b id='kKbps'></b><small>uplink at 60 packets/s incl. IP/UDP</small></div></div></div>
</div>
<div class='widget' style='margin-top:18px'><h3>Packet decoder</h3><p class='small'>Paste any SPRINT packet as hex (a Wireshark capture, the console demo, or the samples) — this is a JavaScript port of <code>tools/decode.py</code>.</p>
<div class='row'><textarea id='decHex' rows='2'>53 12 00 2a 00 15 ff ff ff fb 00 2a 04 00 26 08 08 18 18 00</textarea></div>
<div class='row' style='margin-top:8px'><button class='btn' id='decBtn'>Decode</button><button class='btn alt' data-sample='input'>sample: INPUT K=4</button><button class='btn alt' data-sample='delta'>sample: delta SNAPSHOT</button><button class='btn alt' data-sample='connect'>sample: CONNECT</button><button class='btn alt' data-sample='accept'>sample: ACCEPT</button></div>
<div class='decoded' id='decOut' style='margin-top:12px'></div></div>
</div></section>""")

# ---- implementation
add(f"""<section id='implementation'><div class='wrap'>
<div class='kicker'>6 · Implementation</div><h2>The code, file by file</h2>
<p class='lead'>Python 3, standard library only for the protocol (asyncio UDP, <code>struct</code> for the wire format); matplotlib for graphs and pygame for the game window. {total_lines:,} lines across {len(SRC)} files, all shown below.</p>
<div class='grid g2'>
<div class='tablewrap'><table><thead><tr><th>Module</th><th>Responsibility</th></tr></thead><tbody>
<tr><td><code>sprint/packet.py</code></td><td>12-byte header, seven packet types, serial arithmetic, hexdump.</td></tr>
<tr><td><code>sprint/reliability.py</code></td><td>The <code>Channel</code>: piggybacked acks, RTT (RFC 6298), loss rate, burst-run tracking, reliable message queue with in-order once-only delivery.</td></tr>
<tr><td><code>sprint/snapshot.py</code></td><td>Delta snapshot encoding with per-field masks; redundant input block.</td></tr>
<tr><td><code>sprint/game.py</code></td><td>Orb Rush rules: 1000×600 arena, 60 Hz, dash, orbs, events. Integer-only and deterministic.</td></tr>
<tr><td><code>sprint/server.py</code></td><td>Authoritative asyncio server: sessions, input application, 256-tick history, delta snapshots vs each client's acked baseline, timeouts.</td></tr>
<tr><td><code>sprint/client.py</code></td><td>Prediction, redundant inputs with the adaptive rule, reconciliation, interpolation buffer, bot AI, live status line.</td></tr>
<tr><td><code>sprint/netem.py</code></td><td>User-space emulator: delay, jitter, random or Gilbert–Elliott bursty loss; TCP head-of-line semantics for the baseline.</td></tr>
<tr><td><code>sprint/metrics.py</code></td><td>Every latency, loss, bandwidth and correction metric with percentiles.</td></tr>
<tr><td><code>baseline/</code></td><td>The same game over TCP + newline-JSON, full state, no prediction, Nagle off.</td></tr>
<tr><td><code>testbed/</code></td><td>Experiments A–D and the seven figures.</td></tr>
<tr><td><code>demo/</code></td><td>Console demo, pygame client with HUD, TCP-vs-SPRINT side-by-side.</td></tr>
<tr><td><code>tools/</code>, <code>tests/</code>, <code>docs/</code></td><td>Packet decoder, Wireshark dissector, tc-netem script; 16 unit tests; the formal specification.</td></tr></tbody></table></div>
<div class='card'><h3>Design decisions worth defending</h3>
<ul><li><b>Integer physics.</b> Floating-point rounding can differ between machines; integer rules make prediction bit-exact and corrections zero.</li>
<li><b>Ack-driven baselines.</b> Delta compression against a state the receiver may not have is the classic way to corrupt a client; SPRINT only references acked, decoded snapshots.</li>
<li><b>Reliable events piggyback.</b> No separate reliable channel or ordering queue on the wire; events ride in every packet until acked, so they cost bytes only while unacked.</li>
<li><b>Measurement first.</b> The emulator, the baseline and the benchmark were built before tuning any constant, and the fairness check (equal latency on a clean link) is part of the results.</li>
<li><b>Honest emulation.</b> The TCP loss model is a fast-retransmit stall only, which is kind to TCP; the real gap is larger.</li></ul></div></div>
<h3>Source browser</h3>
<div class='codebrowser'><div class='files' id='codeFiles'>{file_list}</div><div class='view'><div class='head' id='codeHead'></div><pre><code id='codeView'></code></pre></div></div>
</div></section>""")

# ---- testing
add(f"""<section id='testing'><div class='wrap'>
<div class='kicker'>7 · Testing &amp; methodology</div><h2>How it was tested</h2>
<p class='lead'>Both versions of the game run through the same artificial bad network in one process, so they share a clock and the only difference between them is the protocol.</p>
<div class='grid g3'>
<div class='card navy'><h3>Network emulator</h3><p><code>sprint/netem.py</code> delays, jitters and drops every packet in user space; loss can be random or bursty (Gilbert–Elliott, mean burst length 3). For TCP it emulates a fast-retransmit stall of one RTT + three segment intervals per loss. <code>tools/linux_netem.sh</code> applies the same impairment with the Linux kernel's <code>tc netem</code>.</p></div>
<div class='card navy'><h3>Baseline</h3><p>The same Orb Rush game the way a first multiplayer game is usually written: TCP with <code>TCP_NODELAY</code>, one JSON line per message, the full world in every update, no prediction. Its player moves only after a full round trip.</p></div>
<div class='card navy'><h3>Runs</h3><p>One server and two bots per run, 60 inputs/s, 30 snapshots/s, 6 s per point (18 s for bursty loss, because bursts are rare events). Everything appends to <code>results/benchmark.csv</code>; graphs are regenerated from it.</p></div></div>
<div class='tablewrap' style='margin-top:18px'><table><thead><tr><th>Experiment</th><th>What varies</th><th>Question it answers</th></tr></thead><tbody>
<tr><td>A — loss sweep</td><td>loss 0, 1, 2, 5, 10, 20 % at 80 ms RTT; TCP vs SPRINT vs SPRINT with K = 1</td><td>How much does loss hurt each protocol, and does repeating inputs work?</td></tr>
<tr><td>B — RTT sweep</td><td>RTT 20, 50, 100, 150, 250 ms at 2 % loss</td><td>How does felt lag grow with distance?</td></tr>
<tr><td>C — adaptation</td><td>one 24 s run while loss jumps 0 % → 15 % → 3 %</td><td>Does K follow the real loss up and down?</td></tr>
<tr><td>D — bursty loss</td><td>5 % loss in bursts of ~3, 18 s; TCP vs SPRINT vs SPRINT with the rate rule only</td><td>What happens in the hardest case, and what does the burst rule add?</td></tr>
<tr><td>E — scalability</td><td>2, 4, 8, 16 players on one server at 80 ms RTT, 2 % loss</td><td>How do bandwidth per player, packet size and latency grow with player count?</td></tr></tbody></table></div>
<h3>What is measured</h3>
<div class='grid g3'><div class='card'><b>Input delivery latency</b><p class='small'>key press → the server has the input (mean and p99).</p></div><div class='card'><b>Visual response</b><p class='small'>key press → the player's own character moves on screen.</p></div><div class='card'><b>State freshness</b><p class='small'>how old the world the player is looking at is (server → client).</p></div><div class='card'><b>Inputs lost for good</b><p class='small'>key presses the server never received.</p></div><div class='card'><b>Bandwidth</b><p class='small'>per player, each direction, including IP/UDP/TCP headers.</p></div><div class='card'><b>Correction &amp; decodability</b><p class='small'>how far prediction had to be corrected; snapshots that could not be decoded.</p></div></div>
<h3>Unit tests (run at build time of this page)</h3>
<pre>{esc(tests_text)}</pre>
</div></section>""")

# ---- results
add(f"""<section id='results'><div class='wrap'>
<div class='kicker'>8 · Results</div><h2>What the measurements show</h2>
<p class='lead'>SPRINT matches the conventional design on a perfect network and beats it the moment the network misbehaves — while losing no inputs and using a quarter of the bandwidth. Hover any point or bar for the exact value; all values come from <code>results/benchmark.csv</code>.</p>
{summary_table}
<h3>Experiment A — packet loss (RTT 80 ms)</h3>
<div class='grid g2'><div class='card'>{charts['a_mean']}</div><div class='card'>{charts['a_p99']}</div><div class='card'>{charts['a_loss']}</div><div class='card'>{charts['a_state']}</div></div>
<div class='callout'>Reading: on a clean network both protocols deliver inputs in 48 ms at p99, so the comparison is fair. As soon as loss appears the baseline's worst case jumps to ~170 ms and its world state goes stale at over 200 ms (head-of-line blocking), while SPRINT stays near the pure network delay. Without redundancy UDP loses exactly the network's share of inputs; with adaptive K the SPRINT line sits on zero up to 20 % loss.</div>
<div class='grid g2'><div class='card'>{charts['a_vis']}</div><div class='card'>{charts['bw']}</div></div>
<h3>Experiment B — round-trip time (2 % loss)</h3>
<div class='grid g2'><div class='card'>{charts['b_vis']}</div><div class='card'>{charts['b_p99']}</div></div>
<div class='callout'>Reading: the baseline's felt lag tracks the round trip — {B['TCP baseline'][0]['visual_response_mean_ms']:.0f} ms at 20 ms RTT rising to {b250t['visual_response_mean_ms']:.0f} ms at 250 ms — because it must wait for the server. SPRINT's is 0 ms at every RTT; its worst-case input delivery is still 3× lower ({b250s['input_delivery_p99_ms']:.0f} vs {b250t['input_delivery_p99_ms']:.0f} ms at 250 ms RTT).</div>
<h3>Experiment C — the protocol reacting to a changing network</h3>
<div class='grid g2'><div class='card'>{charts['c_loss']}</div><div class='card'>{charts['c_k']}</div></div>
<div class='callout'>Reading: when the emulated loss jumps to 15 % the client's own estimate follows within about 2 s and K steps from 2 to 6; when the loss falls to 3 % K settles at 3–4. Only {C['effective_input_loss_pct']:.2f} % of inputs were lost during the whole 24 s episode.</div>
<h3>Experiment D — bursty loss, the hard case (5 % in bursts of ~3, 18 s runs)</h3>
<div class='grid g3'><div class='card'>{charts['d_p99']}</div><div class='card'>{charts['d_state']}</div><div class='card'>{charts['d_lost']}</div></div>
<div class='callout warn'>Reading, honestly: the rate rule alone loses {D['SPRINT (rate rule only)']['effective_input_loss_pct']:.2f} % of inputs under bursts. Adding the burst rule cuts that 10× to {D['SPRINT']['effective_input_loss_pct']:.2f} %, keeps the world state {D['TCP baseline']['state_latency_p99_ms'] / D['SPRINT']['state_latency_p99_ms']:.1f}× fresher than TCP and is still 25 % faster at the worst case ({D['SPRINT']['input_delivery_p99_ms']:.0f} vs {D['TCP baseline']['input_delivery_p99_ms']:.0f} ms). The price: inputs that survive a long burst arrive late, so p99 rises from {D['SPRINT (rate rule only)']['input_delivery_p99_ms']:.0f} to {D['SPRINT']['input_delivery_p99_ms']:.0f} ms — a lost input traded for a late one. Bursts longer than 12 packets (200 ms outages) still lose inputs; nothing short of retransmission can fix those, and TCP pays for it with 224 ms stale state.</div>
<h3>Experiment E — scalability: more players on one server</h3>
<div class='grid g2'><div class='card'>{charts['e_bw']}</div><div class='card'>{charts['e_pkt']}</div></div>
<div class='callout'>Reading: per-player bandwidth grows with the number of players in both designs — every player must hear about every other player — but 7× slower in SPRINT: {E[('TCP baseline', 2)]['down_kbps_per_client']:.0f} → {E[('TCP baseline', 16)]['down_kbps_per_client']:.0f} kbit/s for TCP + JSON versus {E[('SPRINT', 2)]['down_kbps_per_client']:.0f} → {E[('SPRINT', 16)]['down_kbps_per_client']:.0f} kbit/s for SPRINT at 16 players. The JSON state packet reaches {E[('TCP baseline', 16)]['avg_down_packet_bytes']:.0f} bytes (fragmentation territory on a 1 500-byte MTU); a SPRINT delta stays at {E[('SPRINT', 16)]['avg_down_packet_bytes']:.0f} bytes. Latency does not degrade: SPRINT's input p99 stays at {E[('SPRINT', 16)]['input_delivery_p99_ms']:.0f} ms and state freshness at ≈ 48 ms from 2 to 16 players. For larger arenas the next step is interest management — sending each player only the state near them.</div>
<h3>Bandwidth and packet size</h3>
<div class='grid g2'><div class='card'>{charts['payload']}</div><div class='card'><h3 style='margin-top:0'>Why SPRINT is cheaper even though it repeats inputs</h3><p>A repeated input is one byte. A JSON state line is ~{t0['avg_down_packet_bytes']:.0f} bytes and is sent 30 times a second to every player; a delta snapshot averages {s0['avg_down_packet_bytes']:.0f} bytes. Client → server, SPRINT's binary INPUT packets ({s0['avg_up_packet_bytes']:.0f} B) beat the baseline's JSON input lines ({t0['avg_up_packet_bytes']:.0f} B) even with K copies inside.</p><p class='small'>Under 20 % loss K rises to 6 and the uplink grows from {s0['up_kbps_per_client']:.0f} to {a20s['up_kbps_per_client']:.0f} kbit/s — still below the baseline's {t0['up_kbps_per_client']:.0f}.</p></div></div>
<h3>Every run (the complete benchmark table)</h3>
{full_table}
<h3>The published figures</h3>
<div class='grid g2'>{fig('fig1', 'Figure 1 — input delivery latency vs loss.')}{fig('fig2', 'Figure 2 — inputs lost for good.')}{fig('fig3', 'Figure 3 — state freshness.')}{fig('fig4', 'Figure 4 — felt lag vs RTT.')}{fig('fig5', 'Figure 5 — bandwidth and payload.')}{fig('fig6', 'Figure 6 — adaptation timeline.')}{fig('fig7', 'Figure 7 — bursty loss with and without the burst rule.')}{fig('fig8', 'Figure 8 — scalability from 2 to 16 players.')}</div>
</div></section>""")

# ---- demo
add(f"""<section id='demo'><div class='wrap'>
<div class='kicker'>9 · Demonstrations</div><h2>Seeing it, not just measuring it</h2>
<div class='grid g2'>
{fig('gui', 'The playable pygame client. The HUD shows live RTT, jitter, measured loss, K, undecodable snapshots and the last reconciliation correction; the hollow circle is the last server-confirmed position of the local player.', 700)}
<div><figure class='figure'><img src='{IMG['sbs1']}' alt='side by side at 0.64 s' loading='lazy'><img src='{IMG['sbs2']}' alt='side by side at 2.04 s' loading='lazy' style='margin-top:8px'><figcaption><code>demo/side_by_side.py</code>: TCP (left) and SPRINT (right) receive identical key presses over an identical emulated network (50 ms one-way delay, 5 % loss). 0.14 s after each key change the SPRINT player has already moved while the TCP player has not; in the second frame a lost packet has stalled the TCP stream (RTT 146 ms) while SPRINT has simply raised K to 4.</figcaption></figure></div></div>
<h3>The console demo: <code>python3 -m demo.run_live</code></h3>
{fig('clive', 'Server plus two bot clients on one machine through the emulator (50 ms delay, 8 % loss). Each client measures loss on its own link and picks its own K; the correction stays at 0.0 units.')}
<details><summary>Full trace of the run (packet anatomy + per-second status of both clients)</summary><pre>{esc(trace_text)}</pre></details>
<h3>Reproduce everything</h3>
<pre>pip install -r requirements.txt                 # matplotlib / pygame / pillow (optional extras)
python3 -m demo.run_live --loss 8 --delay 50    # 10-second live demo with decoded packets
python3 -m sprint.server --loss 5 --delay 40    # then, in two more terminals:
python3 -m demo.gui_client --name Harvi --loss 5 --delay 40
python3 -m sprint.client --name Bot --loss 5 --delay 40
python3 -m demo.side_by_side --loss 5 --delay 50
python3 -m testbed.benchmark --duration 6 --reset   # every number (~5 min)
python3 -m testbed.plot_results                     # every graph
python3 -m unittest -v tests.test_protocol          # 16 tests
python3 -m tools.decode 5312000100000000000000010100000000
sudo tools/linux_netem.sh on 40 5 5                 # Linux: real kernel impairment instead of the emulator</pre>
</div></section>""")


# ---- for everyone
add(f"""<section id='everyone'><div class='wrap'>
<div class='kicker'>10 · For everyone</div><h2>The whole idea in plain words</h2>
<p class='lead'>No networking background needed. Each of SPRINT's ideas has an everyday twin.</p>
<div class='grid g2'>
<div class='card teal'><h3>Postcards, not registered mail</h3><p>Registered mail (TCP) guarantees delivery in order, but the whole queue stops when one letter goes missing. Postcards (UDP) can be lost or arrive out of order, but each one gets through on its own. A game would rather have the newest postcard than wait for an old one.</p></div>
<div class='card teal'><h3>A receipt inside every letter</h3><p>Each packet carries a note: “the latest packet I have from you is number 42, and here is a tick-list of the 32 before it”. The sender learns which packets arrived, how long they took and how many were lost — without a single extra packet.</p></div>
<div class='card teal'><h3>Reading a phone number over a bad line</h3><p>On a crackly call you say each digit twice; on a terrible one, four times. SPRINT does the same with key presses: every packet repeats the last K of them, and K is chosen from how bad the line is — including whether losses come in clumps. The missing input arrives with the very next packet, about 16 ms later, instead of one round trip later.</p></div>
<div class='card teal'><h3>Send the change, not the whole scoreboard</h3><p>Instead of re-sending every position thirty times a second, the server sends “player 2 moved to (286, 190)”. The reference point is always the newest snapshot the player's computer has confirmed it received, so the server never describes a change relative to something the player does not have.</p></div>
<div class='card teal'><h3>Registered mail only for what matters</h3><p>Score events, joins and leaves are attached again and again until a receipt proves they arrived, and delivered in order exactly once. Positions are plain postcards: a newer position makes the old one worthless.</p></div>
<div class='card teal'><h3>Walk first, confirm later</h3><p>When you press “right”, your character moves right immediately. When the server's answer arrives, the client puts the character where the server says it was and replays the key presses the server has not seen yet. If nothing went wrong the result is identical and nothing visibly changes — in every run the correction measured 0.0 units.</p></div>
</div>
<div class='callout' style='margin-top:18px'><b>What it adds up to:</b> in a conventional design a key press shows on screen about 100 ms later, and 300 ms or more when packets are dropped. With SPRINT the player's own move shows instantly, no input is lost even when 20 % of packets vanish, and the game uses a quarter of the bandwidth. Try it in the <a href='#lab'>live lab</a>.</div>
</div></section>""")

# ---- deliverables (both review decks as galleries)
def gallery(folder, prefix):
    import glob as _g
    files = sorted(_g.glob(f"{folder}/*.jpg"))
    return "<div class='gallery'>" + "".join(f"<figure><img src='{b64jpg(f)}' alt='{prefix} slide {i + 1}' loading='lazy' class='zoom'><figcaption>{i + 1}</figcaption></figure>" for i, f in enumerate(files)) + "</div>"
add(f"""<section id='deliverables'><div class='wrap'>
<div class='kicker'>11 · Deliverables</div><h2>Everything handed in, in one place</h2>
<div class='grid g3'>
<div class='card navy'><h3>Review-1 deck</h3><p><code>CN-project_24BCE2557_SPRINT.pptx</code> — 13 slides on the course template with speaker notes: title, objective, novelty, methods ×2, output ×7, thanks.</p></div>
<div class='card navy'><h3>Review-2 deck</h3><p><code>CN-project_24BCE2557_SPRINT_Review2.pptx</code> — 14 slides: final protocol, methodology with the real-network validation protocol, progress, ablations, scalability, comparison, conclusion.</p></div>
<div class='card navy'><h3>Project folder</h3><p><code>SPRINT-Protocol.zip</code> — protocol, game, baseline, emulator, benchmark, 8 figures, demos, tools, 16 tests, formal spec, this page's generator. Plus the plain-language guide as a shared document.</p></div></div>
<h3>Review-1 slides (click to enlarge)</h3>{gallery("/home/claude/deck_build/slides_r1", "Review-1")}
<h3>Review-2 slides (click to enlarge)</h3>{gallery("/home/claude/deck_build/slides_r2", "Review-2")}
</div></section>""")

# ---- reviews
add(f"""<section id='reviews'><div class='wrap'>
<div class='kicker'>12 · Review 1 &amp; Review 2</div><h2>What was delivered, and what comes next</h2>
<div class='grid g2'>
<div class='card teal'><h3>Review-1 (21 September 2026) — delivered</h3>
<ul class='check'><li>Problem analysis and objectives.</li><li>Protocol design: header, five mechanisms, adaptive redundancy rule, formal specification.</li><li>Complete implementation: protocol, game, baseline, emulator, benchmark, demos, tools.</li><li>Experiments A–E with graphs; fairness check; ablations (no redundancy; rate rule only); burst-aware rule.</li><li>16 unit tests; live demo; playable client; side-by-side comparison.</li><li>Deliverables: the review deck built on the course template (13 slides with speaker notes), the project folder, the layman's guide, and this page.</li></ul></div>
<div class='card amber'><h3>Review-2 — planned material <span class='badge plan'>plan</span></h3>
<ul class='check'><li class='todo'><b>Real network validation:</b> two machines on the lab LAN with <code>tc netem</code>; Wireshark captures decoded with the SPRINT dissector; compare kernel-netem numbers with the emulator's.</li>
<li><b>Scalability (done, Experiment E):</b> 2 → 16 players; bandwidth per player grows 7× slower than TCP + JSON and latency is unchanged. Still to do: 32 players and interest management for large arenas.</li>
<li class='todo'><b>Lag compensation</b> for player-versus-player interactions (server rewinds to the tick the client saw) and <b>connection cookies</b> against spoofed CONNECT floods.</li>
<li class='todo'><b>Comparison with a library:</b> the same game over ENet or a QUIC datagram stack, same experiments.</li>
<li class='todo'><b>User study:</b> blind A/B play test of TCP vs SPRINT with real players; subjective lag score.</li>
<li class='todo'><b>Final report and demo video</b>; Review-2 deck on the course template (skeleton ready in the project folder).</li></ul></div></div>
<h3>Timeline</h3>
<ul class='timeline'>
<li><b>Week 1–2</b> Topic analysis, protocol design, header and wire format, specification.</li>
<li><b>Week 2–3</b> Server, client, game rules, emulator, TCP baseline; first end-to-end runs.</li>
<li><b>Week 3</b> Benchmark suite, experiments A–D, graphs; ablations; burst rule added after experiment D exposed the weakness of the rate rule alone.</li>
<li><b>Review-1</b> Deck, guide, showcase page, tests, demos.</li>
<li class='plan'><b>Review-2</b> Real-network validation, scalability, lag compensation, library comparison, user study, final report.</li></ul>
</div></section>""")

# ---- faq / glossary / refs
add("<section id='faq'><div class='wrap'><div class='kicker'>13 · Questions an examiner may ask</div><h2>Q&amp;A</h2>" + "".join(f"<details><summary>{esc(q)}</summary><p>{esc(a)}</p></details>" for q, a in qa) + "</div></section>")
add("<section id='glossary'><div class='wrap'><div class='kicker'>14 · Glossary</div><h2>Plain-language glossary</h2><div class='tablewrap'><table><thead><tr><th>Term</th><th>Plain meaning</th></tr></thead><tbody>" +
    "".join(f"<tr><td><b>{esc(t)}</b></td><td>{esc(d)}</td></tr>" for t, d in glossary) + "</tbody></table></div></div></section>")
add("<section id='refs'><div class='wrap'><div class='kicker'>15 · References &amp; further reading</div><h2>Standards and prior work SPRINT builds on</h2><ol>" +
    "".join(f"<li><a href='{u}' target='_blank' rel='noopener'>{esc(t)}</a></li>" for t, u in refs) + "</ol>"
    "<p class='small'>Project deliverables: <code>CN-project_24BCE2557_SPRINT.pptx</code> (Review-1 deck, course template, speaker notes) · <code>CN-project_24BCE2557_SPRINT_Review2.pptx</code> (Review-2 deck) · <code>SPRINT-Protocol.zip</code> (all code, results, spec, tests) · the layman's guide (Claude Doc / PDF) · this page.</p></div></section>")
add("<footer><div class='wrap'>SPRINT — Harvi Bhavin Patel (24BCE2557), BCSE308P Computer Networks Lab, School of Computer Science and Engineering, VIT Vellore. Faculty: Sudarshan Nandy, SCOPE. Built and measured September 2026; every figure on this page is reproducible from the project folder.</div></footer>")
add("<div id='lightbox' role='dialog' aria-label='enlarged image'><img alt=''><button aria-label='close'>✕</button></div>")
add("".join(file_srcs))
add("<script src='https://cdnjs.cloudflare.com/ajax/libs/highlight.js/11.9.0/highlight.min.js'></script>")
add("<script>" + read(f"{SITE}/sim.js") + "</script>")
add("<script>" + read(f"{SITE}/lab.js") + "</script>")
add("<script>" + read(f"{SITE}/app.js") + "</script></body></html>")

html_text = "".join(page)
import re as _re
_n = [0]
def _sec(m):
    _n[0] += 1
    return f"<section id='{m.group(1)}' class='{m.group(2)}reveal'><div class='wrap'><div class='secnum'>{_n[0]:02d}</div>"
html_text = _re.sub(r"<section id='([a-z]+)'(?: class='([^']*)')?><div class='wrap'>", lambda m: _sec(type('M', (), {'group': lambda self, i, m=m: (m.group(1) if i == 1 else ((m.group(2) + ' ') if m.group(2) else ''))})()), html_text)
with open(OUT, "w", encoding="utf-8") as f:
    f.write(html_text)
print(f"wrote {OUT}: {len(html_text) / 1e6:.2f} MB, {total_lines} source lines embedded, {len(charts)} SVG charts")
