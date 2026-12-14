"""
sprint/server.py  --  The authoritative SPRINT game server.

    python -m sprint.server [--port 5000] [--delay 40 --jitter 5 --loss 5]

Responsibilities
  * accept CONNECT, assign a player id, reply ACCEPT (idempotent)
  * receive redundant INPUT blocks; apply every input it has not yet seen,
    in order, once per tick (catch-up if several arrive together)
  * run the world at 60 ticks/s; every 2nd tick send each client a snapshot
    that is a DELTA against the newest snapshot that client has ACKED
  * carry reliable events (joins, leaves, orb pick-ups) inside snapshots
    until they are acknowledged
  * drop clients silent for > 5 s
"""
from __future__ import annotations

import argparse
import asyncio
import struct
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, Optional, Tuple

from .game import (EV_ORB_COLLECTED, EV_PLAYER_JOINED, EV_PLAYER_LEFT, MAX_PLAYERS,
                   SNAPSHOT_EVERY, TICK_RATE, ARENA_W, ARENA_H, World)
from .metrics import Metrics
from .netem import NetEm
from .packet import HEADER_SIZE, Header, PacketType, describe_header, hexdump, seq_gt
from .reliability import Channel, decode_reliable_block, encode_reliable_block
from .snapshot import decode_inputs, encode_snapshot

HISTORY_TICKS = 256
CLIENT_TIMEOUT = 5.0


@dataclass
class Session:
    addr: Tuple[str, int]
    id: int
    name: str
    channel: Channel
    pending_inputs: Dict[int, int] = field(default_factory=dict)   # seq -> buttons (not yet applied)
    last_processed: Optional[int] = None
    snap_seq_to_tick: Dict[int, int] = field(default_factory=dict)
    acked_tick: Optional[int] = None
    last_seen: float = 0.0
    inputs_received: int = 0
    inputs_applied: int = 0


class SprintServer(asyncio.DatagramProtocol):
    def __init__(self, netem: Optional[NetEm] = None, metrics: Optional[Metrics] = None,
                 log: Optional[Callable[[str], None]] = None, trace_packets: int = 0,
                 seed: int = 42):
        self.netem = netem
        self.metrics = metrics
        self.log = log or (lambda s: None)
        self.trace_packets = trace_packets       # hexdump the first N packets sent
        self.world = World()
        self.world.rng.seed(seed)
        self.world.spawn_orbs()
        self.sessions: Dict[Tuple[str, int], Session] = {}
        self.history: Dict[int, World] = {}
        self.transport: Optional[asyncio.DatagramTransport] = None
        self._task: Optional[asyncio.Task] = None
        self.running = False
        self.packets_sent = 0
        self.packets_received = 0
        self.bad_packets = 0

    # ------------------------------------------------------------- asyncio
    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data: bytes, addr):
        try:
            h = Header.unpack(data)
        except ValueError:
            self.bad_packets += 1
            return
        self.packets_received += 1
        if h.ptype == PacketType.CONNECT:
            self._on_connect(h, data, addr)
            return
        s = self.sessions.get(addr)
        if s is None:
            return
        acked = s.channel.on_receive(h)
        if acked is None:
            return
        s.last_seen = time.perf_counter()
        for seq in acked:                       # learn newest snapshot the client owns
            t = s.snap_seq_to_tick.pop(seq, None)
            if t is not None and (s.acked_tick is None or seq_gt(t, s.acked_tick)):
                s.acked_tick = t
        if h.ptype == PacketType.INPUT:
            self._on_input(s, data)
        elif h.ptype == PacketType.DISCONNECT:
            self._remove(s)
        elif h.ptype in (PacketType.PING, PacketType.EVENT):
            items, _ = decode_reliable_block(data, HEADER_SIZE)
            for msg in s.channel.accept_reliable(items):
                self.log(f"[server] reliable msg from {s.name}: {msg!r}")

    # ------------------------------------------------------------ handlers
    def _on_connect(self, h: Header, data: bytes, addr):
        s = self.sessions.get(addr)
        if s is None:
            if len(self.sessions) >= MAX_PLAYERS:
                return
            n = data[HEADER_SIZE]
            name = data[HEADER_SIZE + 1:HEADER_SIZE + 1 + n].decode("utf-8", "replace") or f"p{len(self.sessions) + 1}"
            pid = next(i for i in range(1, MAX_PLAYERS + 1) if all(x.id != i for x in self.sessions.values()))
            s = Session(addr=addr, id=pid, name=name, channel=Channel(), last_seen=time.perf_counter())
            self.sessions[addr] = s
            self.world.add_player(pid, name)
            self.log(f"[server] {name} joined as player {pid} from {addr[0]}:{addr[1]}")
            # tell everyone (reliably) about the newcomer, and tell the newcomer about everyone
            for other in self.sessions.values():
                other.channel.queue_reliable(bytes([EV_PLAYER_JOINED, pid]) + name.encode()[:20])
                if other is not s:
                    s.channel.queue_reliable(bytes([EV_PLAYER_JOINED, other.id]) + other.name.encode()[:20])
        s.channel.on_receive(h)
        hdr = s.channel.make_header(PacketType.ACCEPT, self.world.tick)
        body = struct.pack("!BBBHH", s.id, TICK_RATE, SNAPSHOT_EVERY, ARENA_W, ARENA_H)
        self._send(s, hdr.pack() + body)

    def _on_input(self, s: Session, data: bytes):
        first, buttons, off = decode_inputs(data, HEADER_SIZE)
        s.inputs_received += 1
        for i, b in enumerate(buttons):
            seq = (first + i) & 0xFFFF
            if (s.last_processed is None or seq_gt(seq, s.last_processed)) and seq not in s.pending_inputs:
                s.pending_inputs[seq] = b            # first copy of this input to arrive
                if self.metrics:
                    self.metrics.on_input_delivered(s.name, seq)
        items, _ = decode_reliable_block(data, off)
        for msg in s.channel.accept_reliable(items):
            self.log(f"[server] reliable msg from {s.name}: {msg!r}")

    def _remove(self, s: Session):
        self.sessions.pop(s.addr, None)
        self.world.players.pop(s.id, None)
        self.log(f"[server] {s.name} (player {s.id}) left")
        for other in self.sessions.values():
            other.channel.queue_reliable(bytes([EV_PLAYER_LEFT, s.id]))

    # ------------------------------------------------------------ tick loop
    async def run(self, host: str = "127.0.0.1", port: int = 5000):
        loop = asyncio.get_running_loop()
        await loop.create_datagram_endpoint(lambda: self, local_addr=(host, port))
        self.running = True
        self.log(f"[server] SPRINT server listening on udp://{host}:{port}  "
                 f"tick {TICK_RATE} Hz, snapshots {TICK_RATE // SNAPSHOT_EVERY} Hz"
                 + (f"  netem: {self.netem.describe()}" if self.netem else ""))
        interval = 1.0 / TICK_RATE
        next_t = loop.time()
        try:
            while self.running:
                next_t += interval
                delay = next_t - loop.time()
                if delay > 0:
                    await asyncio.sleep(delay)
                elif delay < -0.25:            # fell far behind: resync instead of spiralling
                    next_t = loop.time()
                self._tick()
        finally:
            if self.transport:
                self.transport.close()

    def stop(self):
        self.running = False

    def _tick(self):
        now = time.perf_counter()
        # 1. apply every pending input, oldest first (normally exactly one per tick)
        for s in list(self.sessions.values()):
            if now - s.last_seen > CLIENT_TIMEOUT:
                self._remove(s)
                continue
            p = self.world.players.get(s.id)
            if p is None or not s.pending_inputs:
                continue
            for seq in sorted(s.pending_inputs, key=lambda x: (x - (s.last_processed or 0)) & 0xFFFF):
                if s.last_processed is not None and not seq_gt(seq, s.last_processed):
                    continue
                self.world.apply_input(p, s.pending_inputs[seq])
                s.last_processed = seq
                p.last_input_seq = seq
                s.inputs_applied += 1
                if self.metrics:
                    self.metrics.on_input_applied(s.name, seq)
            s.pending_inputs.clear()
        # 2. advance the world
        events = self.world.step()
        for ev_type, payload in events:
            for s in self.sessions.values():
                s.channel.queue_reliable(bytes([ev_type]) + payload)
        # 3. remember this tick for delta baselines
        self.history[self.world.tick] = self.world.freeze()
        if len(self.history) > HISTORY_TICKS:
            for t in list(self.history)[:len(self.history) - HISTORY_TICKS]:
                del self.history[t]
        # 4. snapshots
        if self.world.tick % SNAPSHOT_EVERY == 0:
            if self.metrics:
                self.metrics.on_snapshot_generated(self.world.tick)
            for s in list(self.sessions.values()):
                self._send_snapshot(s)

    def _send_snapshot(self, s: Session):
        base_tick = s.acked_tick
        base = self.history.get(base_tick) if base_tick is not None else None
        if base is not None and ((self.world.tick - base_tick) & 0xFFFF) > HISTORY_TICKS - 8:
            base = None
        hdr = s.channel.make_header(PacketType.SNAPSHOT, self.world.tick)
        body = encode_snapshot(self.world, base, base_tick if base is not None else 0xFFFF,
                               s.last_processed if s.last_processed is not None else 0xFFFF)
        rel = encode_reliable_block(s.channel.attach_reliable(hdr))
        s.snap_seq_to_tick[hdr.seq] = self.world.tick
        if len(s.snap_seq_to_tick) > 128:
            for k in list(s.snap_seq_to_tick)[:64]:
                del s.snap_seq_to_tick[k]
        self._send(s, hdr.pack() + body + rel)

    def _send(self, s: Session, data: bytes):
        self.packets_sent += 1
        if self.metrics:
            self.metrics.on_bytes("down", len(data))
        if self.trace_packets > 0:
            self.trace_packets -= 1
            h = Header.unpack(data)
            self.log(f"[server] -> {s.name}  {len(data)} bytes  {describe_header(h)}\n{hexdump(data)}")
        if self.netem:
            self.netem.udp_sendto(self.transport, data, s.addr)
        else:
            self.transport.sendto(data, s.addr)


# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="SPRINT game server")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5000)
    ap.add_argument("--delay", type=float, default=0.0, help="emulated one-way delay ms (applied to packets this side sends)")
    ap.add_argument("--jitter", type=float, default=0.0, help="emulated jitter ms")
    ap.add_argument("--loss", type=float, default=0.0, help="emulated loss percent")
    ap.add_argument("--trace", type=int, default=3, help="hexdump the first N packets sent")
    a = ap.parse_args()
    netem = NetEm(a.delay, a.jitter, a.loss / 100.0) if (a.delay or a.jitter or a.loss) else None
    srv = SprintServer(netem=netem, log=print, trace_packets=a.trace)

    async def _main():
        task = asyncio.create_task(srv.run(a.host, a.port))
        try:
            while True:
                await asyncio.sleep(2.0)
                for s in srv.sessions.values():
                    print(f"[server] {s.name:<8} rtt={s.channel.rtt_ms:5.1f} ms  "
                          f"downlink loss={s.channel.loss_est * 100:4.1f}%  inputs applied={s.inputs_applied}  "
                          f"score={srv.world.players[s.id].score if s.id in srv.world.players else 0}")
        except (KeyboardInterrupt, asyncio.CancelledError):
            srv.stop()
            await task
    try:
        asyncio.run(_main())
    except KeyboardInterrupt:
        print("server stopped")


if __name__ == "__main__":
    main()
