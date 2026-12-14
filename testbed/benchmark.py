"""
testbed/benchmark.py  --  Runs the experiments and writes results/*.csv

    python -m testbed.benchmark [--duration 6] [--quick]

Each run starts a server and two bot clients in ONE process (real sockets on
127.0.0.1, impaired by NetEm in both directions) so all timestamps share a
clock.  Both protocols play the same game with the same bots, tick rates and
network settings; only the protocol differs.

Experiments
  A  loss sweep      RTT 80 ms, loss 0..20 %      TCP  vs SPRINT  vs SPRINT-without-redundancy
  B  RTT sweep       loss 2 %,  RTT 20..250 ms     TCP  vs SPRINT
  C  adaptation      one 24 s SPRINT run while the loss jumps 0% -> 15% -> 3%
  D  bursty loss     RTT 80 ms, 5 % loss in bursts  TCP  vs SPRINT vs SPRINT-rate-rule-only (3x longer runs)
  E  scalability     2, 4, 8, 16 players, RTT 80 ms, 2 % loss   TCP  vs SPRINT (bandwidth/player, packet size, CPU)
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from baseline.tcp_client import TcpGameClient          # noqa: E402
from baseline.tcp_server import TcpGameServer          # noqa: E402
from sprint.client import SprintClient                 # noqa: E402
from sprint.metrics import TCP_IP_OVERHEAD, UDP_IP_OVERHEAD, Metrics   # noqa: E402
from sprint.netem import NetEm                         # noqa: E402
from sprint.server import SprintServer                 # noqa: E402

RESULTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "results")
_port = [6000]


def next_port() -> int:
    _port[0] += 1
    return _port[0]


def make_netems(delay, jitter, loss, burst, seed, n=8):
    """One NetEm per direction (server->clients, each client->server)."""
    return (NetEm(delay, jitter, loss / 100.0, seed=seed, burst_len=burst),
            [NetEm(delay, jitter, loss / 100.0, seed=seed + 1 + i, burst_len=burst) for i in range(max(8, n))])


async def run_sprint(delay, jitter, loss, duration, n_clients=2, redundancy="adaptive", burst=0.0,
                     seed=7, loss_schedule=None):
    m = Metrics()
    down, ups = make_netems(delay, jitter, loss, burst, seed, n_clients)
    srv = SprintServer(netem=down, metrics=m, seed=seed)
    port = next_port()
    st = asyncio.create_task(srv.run(port=port))
    await asyncio.sleep(0.05)
    clients = [SprintClient(f"sprint{i + 1}", netem=ups[i], metrics=m, redundancy=redundancy, seed=seed + i)
               for i in range(n_clients)]
    tasks = [asyncio.create_task(c.run(port=port, duration=duration)) for c in clients]
    if loss_schedule:                                     # [(t_seconds, loss_percent), ...]
        for t, lp in loss_schedule:
            await asyncio.sleep(max(0.0, t - (time.perf_counter() - m.t0)))
            down.loss = lp / 100.0
            for u in ups:
                u.loss = lp / 100.0
    await asyncio.gather(*tasks)
    await asyncio.sleep(0.3)
    srv.stop()
    await st
    s = m.summary(duration, n_clients, UDP_IP_OVERHEAD)
    s["undecodable_snapshots"] = sum(c.undecodable for c in clients)
    s["measured_rtt_ms"] = sum(c.channel.rtt_ms for c in clients) / n_clients
    s["final_K"] = sum(c.K for c in clients) / n_clients
    return s, m


async def run_tcp(delay, jitter, loss, duration, n_clients=2, burst=0.0, seed=7):
    m = Metrics()
    down, ups = make_netems(delay, jitter, loss, burst, seed, n_clients)
    srv = TcpGameServer(netem=down, metrics=m, seed=seed)
    port = next_port()
    st = asyncio.create_task(srv.run(port=port))
    await asyncio.sleep(0.05)
    clients = [TcpGameClient(f"tcp{i + 1}", netem=ups[i], metrics=m, seed=seed + i) for i in range(n_clients)]
    tasks = [asyncio.create_task(c.run(port=port, duration=duration)) for c in clients]
    await asyncio.gather(*tasks)
    await asyncio.sleep(0.3)
    srv.stop()
    await st
    s = m.summary(duration, n_clients, TCP_IP_OVERHEAD)
    s["undecodable_snapshots"] = 0
    s["measured_rtt_ms"] = sum(c.rtt_ms for c in clients) / n_clients
    s["final_K"] = 1
    return s, m


PROTOCOLS = {
    "TCP baseline": lambda **kw: run_tcp(**kw),
    "SPRINT": lambda **kw: run_sprint(redundancy="adaptive", **kw),
    "SPRINT (no redundancy, K=1)": lambda **kw: run_sprint(redundancy="1", **kw),
    "SPRINT (rate rule only)": lambda **kw: run_sprint(redundancy="rate", **kw),
}


async def main_async(duration: float, quick: bool, only: str):
    os.makedirs(RESULTS, exist_ok=True)
    rows = []
    losses = [0, 1, 2, 5, 10, 20] if not quick else [0, 5, 20]
    delays = [10, 25, 50, 75, 125] if not quick else [10, 50, 125]
    exps = [e for e in "ABDEC" if e in only]
    total = (len(losses) * 3 if "A" in exps else 0) + (len(delays) * 2 if "B" in exps else 0) \
        + (3 if "D" in exps else 0) + (8 if "E" in exps else 0) + (1 if "C" in exps else 0)
    done = 0
    t_start = time.time()

    def log_row(exp, proto, delay, jitter, loss, burst, s):
        nonlocal done
        done += 1
        row = {"experiment": exp, "protocol": proto, "one_way_delay_ms": delay, "rtt_ms": 2 * delay,
               "jitter_ms": jitter, "loss_pct": loss, "burst_len": burst, "duration_s": duration,
               "n_clients": 2, "process_cpu_pct": ""}
        row.update(s)
        rows.append(row)
        print(f"[{done:2d}/{total}] {exp:<10} {proto:<28} RTT={2 * delay:3.0f}ms loss={loss:4.1f}%  "
              f"input p99={s['input_delivery_p99_ms']:6.1f}ms  visual={s['visual_response_mean_ms']:6.1f}ms  "
              f"eff.loss={s['effective_input_loss_pct']:5.2f}%  down={s['down_kbps_per_client']:5.1f}kbps  "
              f"({time.time() - t_start:4.0f}s)", flush=True)

    if "A" in exps:                                   # loss sweep
        for loss in losses:
            for proto in ("TCP baseline", "SPRINT", "SPRINT (no redundancy, K=1)"):
                s, _ = await PROTOCOLS[proto](delay=40, jitter=3, loss=loss, duration=duration)
                log_row("A_loss", proto, 40, 3, loss, 0, s)
    if "B" in exps:                                   # RTT sweep
        for d in delays:
            for proto in ("TCP baseline", "SPRINT"):
                s, _ = await PROTOCOLS[proto](delay=d, jitter=3, loss=2, duration=duration)
                log_row("B_rtt", proto, d, 3, 2, 0, s)
    if "D" in exps:                                   # bursty loss: 3x longer, bursts are rare events
        for proto in ("TCP baseline", "SPRINT", "SPRINT (rate rule only)"):
            s, _ = await PROTOCOLS[proto](delay=40, jitter=3, loss=5, duration=duration * 3, burst=3.0)
            log_row("D_burst", proto, 40, 3, 5, 3.0, s)
    if "E" in exps:                                   # scalability: players per server
        for n in ([2, 4, 8, 16] if not quick else [2, 8]):
            for proto in ("TCP baseline", "SPRINT"):
                cpu0 = time.process_time()
                s, _ = await PROTOCOLS[proto](delay=40, jitter=3, loss=2, duration=duration, n_clients=n)
                s["process_cpu_pct"] = (time.process_time() - cpu0) / duration * 100.0
                s["n_clients"] = n
                log_row("E_scale", proto, 40, 3, 2, 0, s)
    if "C" in exps:                                   # adaptation timeline
        adapt_dur = 24.0 if not quick else 12.0
        schedule = [(0, 0), (adapt_dur / 3, 15), (2 * adapt_dur / 3, 3)]
        s, m = await run_sprint(delay=40, jitter=3, loss=0, duration=adapt_dur, loss_schedule=schedule)
        log_row("C_adapt", "SPRINT", 40, 3, -1, 0, s)
        with open(os.path.join(RESULTS, "adaptation_timeline.csv"), "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["t_s", "K", "loss_estimate_pct", "rtt_ms", "true_loss_pct"])
            for t, k, le, rtt in m.timeline:
                true = 0
                for ts, lp in schedule:
                    if t >= ts:
                        true = lp
                w.writerow([f"{t:.3f}", k, f"{le * 100:.2f}", f"{rtt * 1000:.2f}", true])

    # ---- append to CSV (so experiments can be run one at a time) + JSON
    if rows:
        path = os.path.join(RESULTS, "benchmark.csv")
        keys = list(rows[0].keys())
        old = list(csv.DictReader(open(path))) if os.path.exists(path) else []
        for k in (old[0].keys() if old else []):
            if k not in keys:
                keys.append(k)
        with open(path, "w", newline="") as f:             # rewrite with the union of columns
            w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore")
            w.writeheader()
            for r in old + rows:
                w.writerow({k: (f"{v:.4f}" if isinstance(v, float) else v) for k, v in r.items()})
        with open(os.path.join(RESULTS, f"benchmark_{only}.json"), "w") as f:
            json.dump(rows, f, indent=1)
        print(f"\nappended {len(rows)} runs to {path} in {time.time() - t_start:.0f}s")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--duration", type=float, default=6.0, help="seconds per run")
    ap.add_argument("--quick", action="store_true", help="fewer network settings (faster)")
    ap.add_argument("--only", default="ABDC", help="which experiments to run, e.g. A or BD")
    ap.add_argument("--reset", action="store_true", help="delete previous results first")
    a = ap.parse_args()
    if a.reset:
        for fn in ("benchmark.csv", "adaptation_timeline.csv"):
            try:
                os.remove(os.path.join(RESULTS, fn))
            except FileNotFoundError:
                pass
    asyncio.run(main_async(a.duration, a.quick, a.only.upper()))


if __name__ == "__main__":
    main()
