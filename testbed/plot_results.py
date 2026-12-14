"""
testbed/plot_results.py  --  Draws the figures from results/benchmark.csv and
results/adaptation_timeline.csv   (python -m testbed.plot_results)
"""
from __future__ import annotations

import csv
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt   # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS = os.path.join(ROOT, "results")

NAVY, TEAL, RED, GREY, ORANGE = "#2c3e50", "#1abc9c", "#e74c3c", "#7f8c8d", "#f39c12"
STYLE = {
    "TCP baseline": dict(color=RED, marker="s", lw=2.2),
    "SPRINT": dict(color=TEAL, marker="o", lw=2.6),
    "SPRINT (no redundancy, K=1)": dict(color=ORANGE, marker="^", lw=1.8, ls="--"),
}

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 11, "axes.titlesize": 13, "axes.titleweight": "bold",
    "axes.labelsize": 11, "axes.edgecolor": NAVY, "axes.labelcolor": NAVY, "xtick.color": NAVY,
    "ytick.color": NAVY, "axes.spines.top": False, "axes.spines.right": False, "legend.frameon": False,
    "figure.dpi": 150,
})


def load():
    with open(os.path.join(RESULTS, "benchmark.csv")) as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        for k, v in r.items():
            try:
                r[k] = float(v)
            except (TypeError, ValueError):
                pass
    return rows


def series(rows, exp, proto, x, y):
    pts = sorted((r[x], r[y]) for r in rows if r["experiment"] == exp and r["protocol"] == proto)
    return [p[0] for p in pts], [p[1] for p in pts]


def save(fig, name):
    path = os.path.join(RESULTS, name)
    fig.tight_layout()
    fig.savefig(path, facecolor="white")
    plt.close(fig)
    print("wrote", path)


def fig_loss_latency(rows):
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2))
    for ax, metric, title in ((axes[0], "input_delivery_mean_ms", "Average input delivery latency"),
                              (axes[1], "input_delivery_p99_ms", "Worst case (p99) input delivery latency")):
        for proto in ("TCP baseline", "SPRINT (no redundancy, K=1)", "SPRINT"):
            xs, ys = series(rows, "A_loss", proto, "loss_pct", metric)
            ax.plot(xs, ys, label=proto, **STYLE[proto])
        ax.set_xlabel("Network packet loss (%)")
        ax.set_ylabel("Latency: key press -> server has it (ms)")
        ax.set_title(title)
        ax.grid(alpha=0.25)
        ax.set_ylim(bottom=0)
    axes[0].legend(loc="upper left")
    fig.suptitle("Experiment A - RTT 80 ms, inputs 60/s: how loss hurts each protocol", color=NAVY, fontweight="bold")
    save(fig, "fig1_input_latency_vs_loss.png")


def fig_effective_loss(rows):
    fig, ax = plt.subplots(figsize=(6.2, 4.2))
    for proto in ("TCP baseline", "SPRINT (no redundancy, K=1)", "SPRINT"):
        xs, ys = series(rows, "A_loss", proto, "loss_pct", "effective_input_loss_pct")
        ax.plot(xs, ys, label=proto, **STYLE[proto])
    ax.plot([0, 20], [0, 20], color=GREY, ls=":", lw=1, label="network loss (reference)")
    ax.set_xlabel("Network packet loss (%)")
    ax.set_ylabel("Inputs the server never received (%)")
    ax.set_title("Experiment A - inputs lost for good")
    ax.grid(alpha=0.25)
    ax.legend()
    save(fig, "fig2_effective_input_loss.png")


def fig_state_latency(rows):
    fig, ax = plt.subplots(figsize=(6.2, 4.2))
    for proto in ("TCP baseline", "SPRINT"):
        xs, ys = series(rows, "A_loss", proto, "loss_pct", "state_latency_p99_ms")
        ax.plot(xs, ys, label=proto + " (p99)", **STYLE[proto])
        xs, ys = series(rows, "A_loss", proto, "loss_pct", "state_latency_mean_ms")
        st = dict(STYLE[proto])
        st.update(ls=":", lw=1.4, marker=None)
        ax.plot(xs, ys, label=proto + " (mean)", **st)
    ax.set_xlabel("Network packet loss (%)")
    ax.set_ylabel("World-state freshness: server -> client (ms)")
    ax.set_title("Experiment A - how stale is what the player sees?")
    ax.grid(alpha=0.25)
    ax.set_ylim(bottom=0)
    ax.legend()
    save(fig, "fig3_state_latency_vs_loss.png")


def fig_visual_vs_rtt(rows):
    fig, ax = plt.subplots(figsize=(6.6, 4.2))
    for proto in ("TCP baseline", "SPRINT"):
        xs, ys = series(rows, "B_rtt", proto, "rtt_ms", "visual_response_mean_ms")
        ax.plot(xs, ys, label=proto, **STYLE[proto])
    ax.plot([20, 250], [20, 250], color=GREY, ls=":", lw=1, label="= RTT (reference)")
    ax.set_xlabel("Network round-trip time (ms)")
    ax.set_ylabel("Key press -> own player moves on screen (ms)")
    ax.set_title("Experiment B - the lag the player actually feels")
    ax.grid(alpha=0.25)
    ax.set_ylim(bottom=-5)
    ax.legend()
    save(fig, "fig4_visual_response_vs_rtt.png")


def fig_bandwidth(rows):
    sel = [r for r in rows if r["experiment"] == "A_loss" and r["loss_pct"] == 2.0]
    protos = ["TCP baseline", "SPRINT"]
    up = [next(r["up_kbps_per_client"] for r in sel if r["protocol"] == p) for p in protos]
    down = [next(r["down_kbps_per_client"] for r in sel if r["protocol"] == p) for p in protos]
    pkt_up = [next(r["avg_up_packet_bytes"] for r in sel if r["protocol"] == p) for p in protos]
    pkt_down = [next(r["avg_down_packet_bytes"] for r in sel if r["protocol"] == p) for p in protos]
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.2))
    x = [0, 1]
    for ax, vals, title, unit in ((axes[0], (up, down), "Bandwidth per player (incl. IP/UDP/TCP headers)", "kbit/s"),
                                  (axes[1], (pkt_up, pkt_down), "Average payload size", "bytes")):
        w = 0.36
        b1 = ax.bar([i - w / 2 for i in x], vals[0], w, color=NAVY, label="client -> server")
        b2 = ax.bar([i + w / 2 for i in x], vals[1], w, color=TEAL, label="server -> client")
        for bars in (b1, b2):
            for b in bars:
                ax.text(b.get_x() + b.get_width() / 2, b.get_height() * 1.01, f"{b.get_height():.0f}",
                        ha="center", va="bottom", fontsize=10, color=NAVY)
        ax.set_xticks(x)
        ax.set_xticklabels(protos)
        ax.set_ylabel(unit)
        ax.set_title(title)
        ax.legend()
        ax.set_ylim(0, max(max(vals[0]), max(vals[1])) * 1.18)
    save(fig, "fig5_bandwidth.png")


def fig_adaptation():
    path = os.path.join(RESULTS, "adaptation_timeline.csv")
    if not os.path.exists(path):
        return
    with open(path) as f:
        rows = [{k: float(v) for k, v in r.items()} for r in csv.DictReader(f)]
    t = [r["t_s"] for r in rows]
    fig, ax = plt.subplots(figsize=(10, 4.2))
    ax.step(t, [r["true_loss_pct"] for r in rows], where="post", color=RED, lw=2, label="real network loss (%)")
    ax.plot(t, [r["loss_estimate_pct"] for r in rows], color=NAVY, lw=1.4, alpha=0.85, label="client's loss estimate (%)")
    ax.set_xlabel("time (s)")
    ax.set_ylabel("packet loss (%)")
    ax.set_ylim(0, 25)
    ax2 = ax.twinx()
    ax2.step(t, [r["K"] for r in rows], where="post", color=TEAL, lw=2.6, label="K = inputs repeated per packet")
    ax2.set_ylabel("K (redundancy)", color=TEAL)
    ax2.set_ylim(0, 14)
    ax2.spines["right"].set_visible(True)
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="upper left")
    ax.set_title("Experiment C - loss-adaptive redundancy reacting to a changing network")
    ax.grid(alpha=0.25)
    save(fig, "fig6_adaptation_timeline.png")


def fig_burst(rows):
    sel = [r for r in rows if r["experiment"] == "D_burst"]
    if not sel:
        return
    protos = [p for p in ["TCP baseline", "SPRINT (rate rule only)", "SPRINT"] if any(r["protocol"] == p for r in sel)]
    labels = {"TCP baseline": "TCP\nbaseline", "SPRINT (rate rule only)": "SPRINT\nrate rule only", "SPRINT": "SPRINT\nrate + burst rule"}
    colors = {"TCP baseline": RED, "SPRINT (rate rule only)": "#f39c12", "SPRINT": TEAL}
    metrics = [("input_delivery_p99_ms", "input delivery p99 (ms)"), ("state_latency_p99_ms", "state freshness p99 (ms)"),
               ("effective_input_loss_pct", "inputs lost for good (%)")]
    fig, axes = plt.subplots(1, 3, figsize=(11, 4.0))
    for ax, (m, label) in zip(axes, metrics):
        vals = [next(r[m] for r in sel if r["protocol"] == p) for p in protos]
        bars = ax.bar([labels[p] for p in protos], vals, color=[colors[p] for p in protos], width=0.6)
        ax.tick_params(axis="x", labelsize=9)
        for b in bars:
            ax.text(b.get_x() + b.get_width() / 2, b.get_height() * 1.01, f"{b.get_height():.1f}",
                    ha="center", va="bottom", fontsize=10, color=NAVY)
        ax.set_title(label, fontsize=11)
        ax.set_ylim(0, max(vals) * 1.25 + 0.5)
    fig.suptitle("Experiment D - bursty loss (5 %, bursts of ~3 packets), RTT 80 ms, 18 s runs", color=NAVY, fontweight="bold")
    save(fig, "fig7_bursty_loss.png")


def fig_scale(rows):
    sel = [r for r in rows if r["experiment"] == "E_scale"]
    if not sel:
        return
    fig, axes = plt.subplots(1, 3, figsize=(12, 3.9))
    for proto, col, mk in (("TCP baseline", RED, "s"), ("SPRINT", TEAL, "o")):
        rs = sorted([r for r in sel if r["protocol"] == proto], key=lambda r: r["n_clients"])
        n = [r["n_clients"] for r in rs]
        axes[0].plot(n, [r["down_kbps_per_client"] for r in rs], marker=mk, color=col, lw=2.5, label=proto)
        axes[1].plot(n, [r["avg_down_packet_bytes"] for r in rs], marker=mk, color=col, lw=2.5, label=proto)
        axes[2].plot(n, [r["input_delivery_p99_ms"] for r in rs], marker=mk, color=col, lw=2.5, label=proto)
    for ax, t, yl in zip(axes, ("server -> client bandwidth per player", "average server -> client packet", "input delivery p99"),
                         ("kbit/s", "bytes", "ms")):
        ax.set_title(t, fontsize=11); ax.set_xlabel("players per server"); ax.set_ylabel(yl); ax.set_xticks([2, 4, 8, 16]); ax.grid(alpha=0.3); ax.legend(fontsize=9)
        ax.set_ylim(bottom=0)
    fig.suptitle("Experiment E - scalability: more players on one server (RTT 80 ms, 2 % loss)", color=NAVY, fontweight="bold")
    save(fig, "fig8_scalability.png")


def main():
    rows = load()
    fig_scale(rows)
    fig_loss_latency(rows)
    fig_effective_loss(rows)
    fig_state_latency(rows)
    fig_visual_vs_rtt(rows)
    fig_bandwidth(rows)
    fig_adaptation()
    fig_burst(rows)


if __name__ == "__main__":
    main()
