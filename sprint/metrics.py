"""
sprint/metrics.py  --  Measurement bookkeeping.

The benchmark runs server and clients inside ONE process (real UDP/TCP sockets
on 127.0.0.1, impaired by NetEm) so every component shares one clock and
one-way latencies can be measured exactly:

  input_delivery   input generated on client  ->  available at the server
                   (first arrival; the wait for the next simulation tick is
                   identical for every protocol so it is not counted)
  visual_response  input generated on client  ->  own player drawn moved
  state_latency    snapshot generated on server -> received by client
  bandwidth        payload bytes per second in each direction (+ IP/UDP or IP/TCP headers)
  effective_loss   inputs the server never applied
  redundancy       K (inputs per packet) and loss estimate over time (SPRINT)
"""
from __future__ import annotations

import statistics
import time
from collections import defaultdict
from typing import Dict, List, Tuple

UDP_IP_OVERHEAD = 28      # 20 IPv4 + 8 UDP
TCP_IP_OVERHEAD = 40      # 20 IPv4 + 20 TCP (no options)


class Metrics:
    def __init__(self, now=time.perf_counter):
        self.now = now
        self.t0 = now()
        self.input_gen: Dict[Tuple[str, int], float] = {}
        self.input_delivered: Dict[Tuple[str, int], float] = {}   # first time the server had the input
        self.input_applied: Dict[Tuple[str, int], float] = {}
        self.input_visible: Dict[Tuple[str, int], float] = {}
        self.snap_gen: Dict[int, float] = {}            # server tick -> time generated
        self.snap_recv: List[float] = []                # latencies (s)
        self.bytes_up = 0                               # client -> server payload bytes
        self.bytes_down = 0                             # server -> client payload bytes
        self.pkts_up = 0
        self.pkts_down = 0
        self.timeline: List[Tuple[float, int, float, float]] = []   # (t, K, loss_est, rtt)
        self.corrections: List[float] = []             # prediction error at reconciliation (units)
        self.extra: Dict[str, float] = {}

    # ------------------------------------------------------------ events
    def on_input_generated(self, client: str, seq: int) -> None:
        self.input_gen[(client, seq)] = self.now()

    def on_input_delivered(self, client: str, seq: int) -> None:
        k = (client, seq)
        if k not in self.input_delivered:
            self.input_delivered[k] = self.now()

    def on_input_applied(self, client: str, seq: int) -> None:
        k = (client, seq)
        if k not in self.input_applied:
            self.input_applied[k] = self.now()

    def on_input_visible(self, client: str, seq: int) -> None:
        k = (client, seq)
        if k not in self.input_visible:
            self.input_visible[k] = self.now()

    def on_snapshot_generated(self, tick: int) -> None:
        self.snap_gen[tick] = self.now()

    def on_snapshot_received(self, tick: int) -> None:
        t = self.snap_gen.get(tick)
        if t is not None:
            self.snap_recv.append(self.now() - t)

    def on_bytes(self, direction: str, n: int) -> None:
        if direction == "up":
            self.bytes_up += n
            self.pkts_up += 1
        else:
            self.bytes_down += n
            self.pkts_down += 1

    def on_timeline(self, k: int, loss_est: float, rtt: float) -> None:
        self.timeline.append((self.now() - self.t0, k, loss_est, rtt))

    # ----------------------------------------------------------- summary
    @staticmethod
    def _stats(xs: List[float]) -> Dict[str, float]:
        if not xs:
            return {"mean": 0.0, "p50": 0.0, "p95": 0.0, "p99": 0.0, "max": 0.0, "n": 0}
        s = sorted(xs)

        def pct(p):
            return s[min(len(s) - 1, int(round(p * (len(s) - 1))))]
        return {"mean": statistics.fmean(s), "p50": pct(0.5), "p95": pct(0.95),
                "p99": pct(0.99), "max": s[-1], "n": len(s)}

    def summary(self, duration: float, n_clients: int, overhead: int, tail: float = 0.75) -> Dict[str, float]:
        """`tail`: inputs generated in the last `tail` seconds are excluded - they
        were still in flight when the run ended and would count as lost."""
        cutoff = self.t0 + duration - tail
        gen = {k: t for k, t in self.input_gen.items() if t <= cutoff}
        deliv = [(self.input_delivered[k] - t) * 1000 for k, t in gen.items() if k in self.input_delivered]
        vis = [(self.input_visible[k] - t) * 1000 for k, t in gen.items() if k in self.input_visible]
        state = [x * 1000 for x in self.snap_recv]
        n_inputs = len(gen)
        lost = sum(1 for k in gen if k not in self.input_applied)
        d = self._stats(deliv)
        v = self._stats(vis)
        s = self._stats(state)
        out = {
            "inputs_generated": n_inputs,
            "inputs_lost": lost,
            "effective_input_loss_pct": 100.0 * lost / n_inputs if n_inputs else 0.0,
            "input_delivery_mean_ms": d["mean"], "input_delivery_p50_ms": d["p50"],
            "input_delivery_p95_ms": d["p95"], "input_delivery_p99_ms": d["p99"], "input_delivery_max_ms": d["max"],
            "visual_response_mean_ms": v["mean"], "visual_response_p99_ms": v["p99"],
            "state_latency_mean_ms": s["mean"], "state_latency_p99_ms": s["p99"], "state_latency_max_ms": s["max"],
            "up_kbps_per_client": 8 * (self.bytes_up + overhead * self.pkts_up) / duration / 1000 / max(1, n_clients),
            "down_kbps_per_client": 8 * (self.bytes_down + overhead * self.pkts_down) / duration / 1000 / max(1, n_clients),
            "avg_up_packet_bytes": (self.bytes_up / self.pkts_up) if self.pkts_up else 0.0,
            "avg_down_packet_bytes": (self.bytes_down / self.pkts_down) if self.pkts_down else 0.0,
            "avg_correction_units": statistics.fmean(self.corrections) if self.corrections else 0.0,
        }
        out.update(self.extra)
        return out
