"""
baseline/tcp_client.py  --  Naive TCP/JSON client: sends one JSON input line
per tick, draws exactly what the last full-state message said.  Its own
player therefore only moves after a full round trip (input up, state down).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import socket
import time
from collections import deque
from typing import Callable, Deque, Dict, Optional, Tuple

from sprint.game import TICK_RATE, Orb, Player, World, bot_buttons
from sprint.metrics import Metrics
from sprint.netem import NetEm

INPUT_INTERVAL = 1.0 / TICK_RATE


class TcpGameClient:
    def __init__(self, name: str, netem: Optional[NetEm] = None, metrics: Optional[Metrics] = None,
                 input_source: Optional[Callable[["TcpGameClient"], int]] = None,
                 log: Optional[Callable[[str], None]] = None, seed: int = 1):
        self.name = name
        self.netem = netem
        self.metrics = metrics
        self.input_source = input_source
        self.log = log or (lambda s: None)
        self.rng = random.Random(seed)
        self.my_id: Optional[int] = None
        self.connected = False
        self.running = False
        self.client_tick = 0
        self.next_seq = 0
        self.world: Optional[World] = None          # exactly what the server last told us
        self.snapshots: Deque[Tuple[float, int, World]] = deque(maxlen=64)
        self.names: Dict[int, str] = {}
        self.buttons = 0
        self.last_processed = -1
        self.pending_visible: Dict[int, float] = {}
        self.snapshots_received = 0
        self.writer: Optional[asyncio.StreamWriter] = None
        self.reader: Optional[asyncio.StreamReader] = None
        self.send_times: Dict[int, float] = {}
        self.rtt_ms = 0.0

    @property
    def me(self) -> Optional[Player]:
        return self.world.players.get(self.my_id) if (self.world and self.my_id is not None) else None

    async def run(self, host: str = "127.0.0.1", port: int = 5001, duration: Optional[float] = None):
        loop = asyncio.get_running_loop()
        self.reader, self.writer = await asyncio.open_connection(host, port)
        sock = self.writer.get_extra_info("socket")
        if sock is not None:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.running = True
        self._send({"t": "hello", "name": self.name}, 0.0)
        reader_task = asyncio.create_task(self._read_loop())
        interval = INPUT_INTERVAL
        next_t = loop.time()
        t_end = loop.time() + duration if duration else None
        try:
            while self.running and (t_end is None or loop.time() < t_end):
                next_t += interval
                delay = next_t - loop.time()
                if delay > 0:
                    await asyncio.sleep(delay)
                elif delay < -0.25:
                    next_t = loop.time()
                if self.connected:
                    self._tick()
        finally:
            self.running = False
            reader_task.cancel()
            self.writer.close()

    def stop(self):
        self.running = False

    async def _read_loop(self):
        try:
            while self.running:
                line = await self.reader.readline()
                if not line:
                    break
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if msg.get("t") == "welcome":
                    self.my_id = msg["id"]
                    self.connected = True
                    self.log(f"[{self.name}] connected (tcp): I am player {self.my_id}")
                elif msg.get("t") == "state":
                    self._on_state(msg)
        except (asyncio.CancelledError, ConnectionError, asyncio.IncompleteReadError):
            pass

    def _on_state(self, msg: dict):
        now = time.perf_counter()
        w = World(tick=msg["tick"])
        for pd in msg["players"]:
            p = Player(pd["id"], pd["name"], pd["x"], pd["y"], pd["score"], 1 if pd["dash"] else 0)
            w.players[p.id] = p
            self.names[p.id] = p.name
        for oid, x, y in msg["orbs"]:
            w.orbs[oid] = Orb(oid, x, y)
        self.world = w
        self.snapshots.append((now, w.tick, w))
        self.snapshots_received += 1
        lp = msg.get("lp", -1)
        if lp > self.last_processed:
            self.last_processed = lp
            t0 = self.send_times.pop(lp, None)
            if t0 is not None:
                self.rtt_ms = (now - t0) * 1000
            for seq in [s for s in self.pending_visible if s <= lp]:
                del self.pending_visible[seq]
                if self.metrics:
                    self.metrics.on_input_visible(self.name, seq)
        if self.metrics:
            self.metrics.on_snapshot_received(w.tick)

    def _tick(self):
        self.client_tick += 1
        if self.input_source is not None:
            self.buttons = self.input_source(self)
        elif self.me is not None:
            self.buttons = bot_buttons(self.world, self.me, self.rng)
        seq = self.next_seq
        self.next_seq += 1
        now = time.perf_counter()
        self.send_times[seq] = now
        if len(self.send_times) > 600:
            self.send_times.pop(next(iter(self.send_times)))
        self.pending_visible[seq] = now
        if self.metrics:
            self.metrics.on_input_generated(self.name, seq)
        self._send({"t": "input", "seq": seq, "b": self.buttons}, INPUT_INTERVAL)

    def _send(self, obj: dict, interval: float):
        data = (json.dumps(obj, separators=(",", ":")) + "\n").encode()
        if self.metrics:
            self.metrics.on_bytes("up", len(data))
        if self.netem:
            self.netem.tcp_write(self.writer, data, interval)
        else:
            self.writer.write(data)

    def status_line(self) -> str:
        me = self.me
        return (f"[{self.name}] tick={self.client_tick:<5} rtt~{self.rtt_ms:5.1f}ms "
                f"pos=({me.x if me else 0},{me.y if me else 0}) score={me.score if me else 0} "
                f"states={self.snapshots_received}")


def main():
    ap = argparse.ArgumentParser(description="Baseline TCP/JSON bot client")
    ap.add_argument("--name", default="tcpbot")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5001)
    ap.add_argument("--delay", type=float, default=0.0)
    ap.add_argument("--jitter", type=float, default=0.0)
    ap.add_argument("--loss", type=float, default=0.0)
    ap.add_argument("--duration", type=float, default=0.0)
    a = ap.parse_args()
    netem = NetEm(a.delay, a.jitter, a.loss / 100.0) if (a.delay or a.jitter or a.loss) else None
    cl = TcpGameClient(a.name, netem=netem, log=print)

    async def _main():
        task = asyncio.create_task(cl.run(a.host, a.port, a.duration or None))
        try:
            while not task.done():
                await asyncio.sleep(1.0)
                if cl.connected:
                    print(cl.status_line())
        except (KeyboardInterrupt, asyncio.CancelledError):
            cl.stop()
        await task
    try:
        asyncio.run(_main())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
