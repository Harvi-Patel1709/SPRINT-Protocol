"""
sprint/client.py  --  The SPRINT client (headless / bot).  The pygame client in
demo/gui_client.py wraps this same class and only adds drawing.

    python -m sprint.client --name Harvi [--host 127.0.0.1 --port 5000] [--delay 40 --loss 5]

What happens 60 times a second (one client tick):
  1. read the buttons (keyboard or bot AI)
  2. PREDICT: apply them to our own player immediately - the local player
     never waits for the server, so the game feels instant
  3. send an INPUT packet that repeats the last K inputs (K adapts to the
     measured packet loss: 2 when the network is clean, up to 12 when it is bad)
When a SNAPSHOT arrives:
  4. rebuild the world from the delta; ack it (only if we could decode it)
  5. RECONCILE: take the server's authoritative position for us and re-apply
     the inputs the server has not processed yet - so prediction and truth
     agree bit-for-bit, with no rubber-banding when nothing went wrong
  6. hand reliable events (joins, pick-ups) to the application in order
"""
from __future__ import annotations

import argparse
import asyncio
import math
import random
import struct
import time
from collections import OrderedDict, deque
from typing import Callable, Deque, Dict, List, Optional, Tuple

from .game import (EV_ORB_COLLECTED, EV_PLAYER_JOINED, EV_PLAYER_LEFT, TICK_RATE,
                   Player, World, bot_buttons)
from .metrics import Metrics
from .netem import NetEm
from .packet import HEADER_SIZE, Header, PacketType, describe_header, hexdump, seq_gt
from .reliability import Channel, decode_reliable_block, encode_reliable_block
from .snapshot import decode_snapshot, encode_inputs

K_MIN, K_MAX = 2, 12
K_BURST_MAX = 12                 # never more copies than the hard ceiling
K_START = 4                      # conservative until we have measured the network
MIN_LOSS_SAMPLES = 50
RESIDUAL_LOSS_TARGET = 1e-4      # we want P(input never arrives) below this (random loss)
BURST_TARGET = 1e-2              # ... and P(a loss burst outlasts K packets) below this (bursty loss)
HISTORY_TICKS = 256


def choose_redundancy(loss_est: float, samples: int = MIN_LOSS_SAMPLES,
                      longest_run: int = 0, mean_run: float = 1.0) -> int:
    """The loss-adaptive, burst-aware redundancy rule.

    K_rate  = smallest K with p^K <= 1e-4               (independent random loss)
    K_burst = smallest K with P(burst > K) <= 1e-2,      (bursty loss; bursts are
              bursts ~ geometric with mean L:            geometric in a Gilbert-
              ((L-1)/L)^K <= 1e-2, and at least          Elliott channel)
              longest observed burst + 1
    K = clamp(max(K_rate, K_burst), K_MIN, K_MAX)
    Until `samples` packets have been resolved we do not trust the estimate
    and stay at K_START.  Isolated losses (L ~ 1) leave K_burst at 0, so on a
    random-loss link the rate rule alone decides."""
    k_burst = longest_run + 1 if longest_run else 0
    if mean_run > 1.05:
        q = (mean_run - 1.0) / mean_run                      # P(a burst continues one more packet)
        k_burst = max(k_burst, math.ceil(math.log(BURST_TARGET) / math.log(q)))
    k_burst = min(K_BURST_MAX, k_burst)
    if samples < MIN_LOSS_SAMPLES:
        return max(K_START, k_burst)
    p = max(loss_est, 1e-3)
    k_rate = K_MAX if p >= 1.0 else math.ceil(math.log(RESIDUAL_LOSS_TARGET) / math.log(p))
    return max(K_MIN, min(K_MAX, max(k_rate, k_burst)))


class SprintClient(asyncio.DatagramProtocol):
    def __init__(self, name: str, netem: Optional[NetEm] = None, metrics: Optional[Metrics] = None,
                 input_source: Optional[Callable[["SprintClient"], int]] = None,
                 redundancy: str = "adaptive", log: Optional[Callable[[str], None]] = None,
                 trace_packets: int = 0, seed: int = 1,
                 on_event: Optional[Callable[[int, bytes], None]] = None):
        self.name = name
        self.netem = netem
        self.metrics = metrics
        self.input_source = input_source
        self.redundancy = redundancy          # "adaptive" or a fixed integer as string
        self.log = log or (lambda s: None)
        self.trace_packets = trace_packets
        self.rng = random.Random(seed)
        self.on_event = on_event
        self.channel = Channel()
        self.transport: Optional[asyncio.DatagramTransport] = None
        self.server_addr: Optional[Tuple[str, int]] = None
        self.my_id: Optional[int] = None
        self.connected = False
        self.running = False
        self.client_tick = 0
        # prediction state
        self.next_input_seq = 0
        self.inputs: "OrderedDict[int, int]" = OrderedDict()     # seq -> buttons awaiting server confirmation
        self.me: Optional[Player] = None                         # predicted local player
        self.state_after: "OrderedDict[int, Player]" = OrderedDict()   # seq -> predicted state after that input
        self.buttons = 0
        # world state
        self.world: Optional[World] = None                       # newest authoritative world
        self.history: Dict[int, World] = {}
        self.snapshots: Deque[Tuple[float, int, World]] = deque(maxlen=64)   # (recv_time, tick, world) for interpolation
        self.names: Dict[int, str] = {}
        self.events: Deque[str] = deque(maxlen=8)
        self.last_processed: Optional[int] = None
        self.K = K_MIN
        self.snapshots_received = 0
        self.undecodable = 0
        self.last_correction = 0.0
        self.server_tick_rate = TICK_RATE

    # ------------------------------------------------------------- asyncio
    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data: bytes, addr):
        try:
            h = Header.unpack(data)
        except ValueError:
            return
        if h.ptype == PacketType.ACCEPT:
            self.channel.on_receive(h)
            if not self.connected:
                self.my_id, self.server_tick_rate, _, _, _ = struct.unpack_from("!BBBHH", data, HEADER_SIZE)
                self.connected = True
                self.me = Player(self.my_id, self.name)
                self.log(f"[{self.name}] connected: I am player {self.my_id}")
            return
        if h.ptype == PacketType.SNAPSHOT:
            acked = self.channel.on_receive(h, acknowledge=False)
            if acked is None:
                return
            self._on_snapshot(h, data)
        elif h.ptype in (PacketType.EVENT, PacketType.PING):
            if self.channel.on_receive(h) is None:
                return
            items, _ = decode_reliable_block(data, HEADER_SIZE)
            self._deliver_events(items)

    # ------------------------------------------------------------ snapshot
    def _on_snapshot(self, h: Header, data: bytes):
        world, last_processed, base_tick, off = decode_snapshot(data, HEADER_SIZE, h.tick, self.history)
        if world is None:
            self.undecodable += 1
            return                                   # do NOT ack what we cannot apply
        self.channel.acknowledge(h.seq)
        self.snapshots_received += 1
        now = time.perf_counter()
        self.history[h.tick] = world
        if len(self.history) > HISTORY_TICKS:
            for t in list(self.history)[:len(self.history) - HISTORY_TICKS]:
                del self.history[t]
        self.world = world
        self.snapshots.append((now, h.tick, world))
        if self.metrics:
            self.metrics.on_snapshot_received(h.tick)
        # ---- reconciliation of our own player
        if last_processed != 0xFFFF:
            self.last_processed = last_processed
            for seq in list(self.inputs):
                if not seq_gt(seq, last_processed):
                    del self.inputs[seq]
            for seq in list(self.state_after):
                if seq != last_processed and not seq_gt(seq, last_processed):
                    del self.state_after[seq]
        srv_me = world.players.get(self.my_id)
        if srv_me is not None and self.me is not None:
            expected = self.state_after.get(last_processed) if last_processed != 0xFFFF else None
            if expected is not None:
                # what we predicted for the moment the server processed input L
                err = math.hypot(srv_me.x - expected.x, srv_me.y - expected.y)
                self.last_correction = err
                if self.metrics:
                    self.metrics.corrections.append(err)
                if err == 0.0:
                    self.me.score = srv_me.score          # prediction was exact: keep it
                    self._deliver_events(decode_reliable_block(data, off)[0])
                    return
                me = srv_me.copy()                        # misprediction: rewind & replay
                me.name = self.name
                me.dash_ticks, me.cooldown = expected.dash_ticks, expected.cooldown
            else:
                me = srv_me.copy()
                me.name = self.name
            for seq, buttons in self.inputs.items():
                World.apply_input(me, buttons)
                self.state_after[seq] = me.copy()
            self.me = me
        # ---- reliable events
        items, _ = decode_reliable_block(data, off)
        self._deliver_events(items)

    def _deliver_events(self, items):
        for msg in self.channel.accept_reliable(items):
            if not msg:
                continue
            ev = msg[0]
            if ev == EV_PLAYER_JOINED:
                self.names[msg[1]] = msg[2:].decode("utf-8", "replace")
                self.events.append(f"{self.names[msg[1]]} joined")
            elif ev == EV_PLAYER_LEFT:
                self.events.append(f"{self.names.pop(msg[1], 'player')} left")
            elif ev == EV_ORB_COLLECTED:
                pid, oid = msg[1], msg[2]
                score = int.from_bytes(msg[3:5], "big")
                self.events.append(f"{self.names.get(pid, 'player ' + str(pid))} collected orb {oid} ({score} pts)")
            if self.on_event:
                self.on_event(ev, msg[1:])

    # ---------------------------------------------------------- tick loop
    async def run(self, host: str = "127.0.0.1", port: int = 5000, duration: Optional[float] = None):
        loop = asyncio.get_running_loop()
        self.server_addr = (host, port)
        await loop.create_datagram_endpoint(lambda: self, remote_addr=self.server_addr)
        self.running = True
        interval = 1.0 / TICK_RATE
        next_t = loop.time()
        t_end = loop.time() + duration if duration else None
        last_connect = 0.0
        try:
            while self.running and (t_end is None or loop.time() < t_end):
                next_t += interval
                delay = next_t - loop.time()
                if delay > 0:
                    await asyncio.sleep(delay)
                elif delay < -0.25:
                    next_t = loop.time()
                if not self.connected:
                    if loop.time() - last_connect > 0.25:
                        self._send_connect()
                        last_connect = loop.time()
                    continue
                self._tick()
        finally:
            if self.connected and self.transport and not self.transport.is_closing():
                hdr = self.channel.make_header(PacketType.DISCONNECT, self.client_tick)
                self._send(hdr.pack())
            self.running = False
            if self.transport:
                self.transport.close()

    def stop(self):
        self.running = False

    def _send_connect(self):
        hdr = self.channel.make_header(PacketType.CONNECT, 0)
        nm = self.name.encode("utf-8")[:20]
        self._send(hdr.pack() + bytes([len(nm)]) + nm)

    def _tick(self):
        self.client_tick = (self.client_tick + 1) & 0xFFFF
        # 1. buttons
        if self.input_source is not None:
            self.buttons = self.input_source(self)
        elif self.world is not None and self.me is not None:
            self.buttons = bot_buttons(self.world, self.me, self.rng)
        # 2. predict immediately
        seq = self.next_input_seq
        self.next_input_seq = (self.next_input_seq + 1) & 0xFFFF
        if self.next_input_seq == 0xFFFF:                 # 0xFFFF is reserved for "none"
            self.next_input_seq = 0
        self.inputs[seq] = self.buttons
        if len(self.inputs) > 240:                        # server silent for 4 s: stop accumulating
            self.inputs.popitem(last=False)
        if self.me is not None:
            World.apply_input(self.me, self.buttons)
            self.state_after[seq] = self.me.copy()
            if len(self.state_after) > 240:
                self.state_after.popitem(last=False)
        if self.metrics:
            self.metrics.on_input_generated(self.name, seq)
            self.metrics.on_input_visible(self.name, seq)   # predicted => visible this very frame
        # 3. redundancy
        if self.redundancy == "adaptive":                 # rate rule + burst rule (the SPRINT default)
            self.K = choose_redundancy(self.channel.loss_est, len(self.channel.outcomes),
                                       self.channel.longest_loss_run, self.channel.mean_loss_run)
        elif self.redundancy == "rate":                   # rate rule only (ablation)
            self.K = choose_redundancy(self.channel.loss_est, len(self.channel.outcomes), 0)
        else:
            self.K = max(1, int(self.redundancy))
        k = min(self.K, len(self.inputs))
        recent = list(self.inputs.items())[-k:]
        hdr = self.channel.make_header(PacketType.INPUT, self.client_tick)
        body = encode_inputs(recent[0][0], [b for _, b in recent])
        rel = encode_reliable_block(self.channel.attach_reliable(hdr))
        self._send(hdr.pack() + body + rel)
        if self.metrics and self.client_tick % 6 == 0:
            self.metrics.on_timeline(self.K, self.channel.loss_est, self.channel.srtt or 0.0)

    def _send(self, data: bytes):
        if self.metrics:
            self.metrics.on_bytes("up", len(data))
        if self.trace_packets > 0:
            self.trace_packets -= 1
            self.log(f"[{self.name}] -> server  {len(data)} bytes  {describe_header(Header.unpack(data))}\n{hexdump(data)}")
        if self.netem:
            self.netem.udp_sendto(self.transport, data, self.server_addr)
        else:
            self.transport.sendto(data, self.server_addr)

    # ------------------------------------------------------------ helpers
    def status_line(self) -> str:
        me = self.me
        return (f"[{self.name}] tick={self.client_tick:<5} rtt={self.channel.rtt_ms:5.1f}ms "
                f"jitter={self.channel.jitter_ms:4.1f}ms uplink loss est={self.channel.loss_est * 100:4.1f}% "
                f"K={self.K:<2} pos=({me.x if me else 0},{me.y if me else 0}) score={me.score if me else 0} "
                f"correction={self.last_correction:4.1f}u snaps={self.snapshots_received}")


# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="SPRINT headless/bot client")
    ap.add_argument("--name", default="bot")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5000)
    ap.add_argument("--delay", type=float, default=0.0, help="emulated one-way delay ms for packets this side sends")
    ap.add_argument("--jitter", type=float, default=0.0)
    ap.add_argument("--loss", type=float, default=0.0, help="emulated loss percent")
    ap.add_argument("--duration", type=float, default=0.0, help="seconds to run (0 = forever)")
    ap.add_argument("--redundancy", default="adaptive", help="'adaptive' (rate+burst rule), 'rate' (rate rule only) or a fixed K")
    ap.add_argument("--trace", type=int, default=3)
    a = ap.parse_args()
    netem = NetEm(a.delay, a.jitter, a.loss / 100.0) if (a.delay or a.jitter or a.loss) else None
    cl = SprintClient(a.name, netem=netem, redundancy=a.redundancy, log=print, trace_packets=a.trace)

    async def _main():
        task = asyncio.create_task(cl.run(a.host, a.port, a.duration or None))
        try:
            while not task.done():
                await asyncio.sleep(1.0)
                if cl.connected:
                    print(cl.status_line())
                    for e in list(cl.events):
                        print(f"   event: {e}")
                    cl.events.clear()
        except (KeyboardInterrupt, asyncio.CancelledError):
            cl.stop()
        await task
    try:
        asyncio.run(_main())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
