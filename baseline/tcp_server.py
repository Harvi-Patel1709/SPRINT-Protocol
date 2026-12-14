"""
baseline/tcp_server.py  --  The "textbook" way a first multiplayer game is
usually written, used as the comparison baseline:

  * TCP stream (reliable, ordered) with TCP_NODELAY (Nagle off, to be fair)
  * newline-delimited JSON messages
  * every snapshot is the FULL world state (no deltas)
  * no redundancy, no client prediction - the client simply draws whatever
    the last message said

Same game rules (sprint.game.World), same tick and snapshot rates as SPRINT.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import socket
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, Optional

from sprint.game import MAX_PLAYERS, SNAPSHOT_EVERY, TICK_RATE, World
from sprint.metrics import Metrics
from sprint.netem import NetEm

SNAPSHOT_INTERVAL = SNAPSHOT_EVERY / TICK_RATE
CLIENT_TIMEOUT = 5.0


@dataclass
class TcpSession:
    id: int
    name: str
    writer: asyncio.StreamWriter
    pending: Dict[int, int] = field(default_factory=dict)
    last_processed: int = -1
    last_seen: float = 0.0
    inputs_applied: int = 0


class TcpGameServer:
    def __init__(self, netem: Optional[NetEm] = None, metrics: Optional[Metrics] = None,
                 log: Optional[Callable[[str], None]] = None, seed: int = 42):
        self.netem = netem
        self.metrics = metrics
        self.log = log or (lambda s: None)
        self.world = World()
        self.world.rng.seed(seed)
        self.world.spawn_orbs()
        self.sessions: Dict[int, TcpSession] = {}
        self.running = False
        self.server: Optional[asyncio.AbstractServer] = None
        self.packets_sent = 0
        self.bytes_sent = 0

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        sock = writer.get_extra_info("socket")
        if sock is not None:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        s: Optional[TcpSession] = None
        try:
            while self.running:
                line = await reader.readline()
                if not line:
                    break
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if msg.get("t") == "hello":
                    if len(self.sessions) >= MAX_PLAYERS:
                        break
                    pid = next(i for i in range(1, MAX_PLAYERS + 1) if i not in self.sessions)
                    s = TcpSession(pid, msg.get("name", f"p{pid}"), writer, last_seen=time.perf_counter())
                    self.sessions[pid] = s
                    self.world.add_player(pid, s.name)
                    self.log(f"[tcp-server] {s.name} joined as player {pid}")
                    self._send(s, {"t": "welcome", "id": pid, "tick_rate": TICK_RATE}, 0.0)
                elif msg.get("t") == "input" and s is not None:
                    s.last_seen = time.perf_counter()
                    seq = int(msg["seq"])
                    if seq > s.last_processed and seq not in s.pending:
                        s.pending[seq] = int(msg["b"])
                        if self.metrics:
                            self.metrics.on_input_delivered(s.name, seq)
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            if s is not None:
                self.sessions.pop(s.id, None)
                self.world.players.pop(s.id, None)
                self.log(f"[tcp-server] {s.name} left")
            writer.close()

    def _send(self, s: TcpSession, obj: dict, interval: float):
        data = (json.dumps(obj, separators=(",", ":")) + "\n").encode()
        self.packets_sent += 1
        self.bytes_sent += len(data)
        if self.metrics:
            self.metrics.on_bytes("down", len(data))
        if self.netem:
            self.netem.tcp_write(s.writer, data, interval)
        else:
            s.writer.write(data)

    async def run(self, host: str = "127.0.0.1", port: int = 5001):
        self.running = True
        self.server = await asyncio.start_server(self._handle, host, port)
        self.log(f"[tcp-server] baseline TCP/JSON server listening on tcp://{host}:{port}"
                 + (f"  netem: {self.netem.describe()}" if self.netem else ""))
        loop = asyncio.get_running_loop()
        interval = 1.0 / TICK_RATE
        next_t = loop.time()
        try:
            while self.running:
                next_t += interval
                delay = next_t - loop.time()
                if delay > 0:
                    await asyncio.sleep(delay)
                elif delay < -0.25:
                    next_t = loop.time()
                self._tick()
        finally:
            self.server.close()

    def stop(self):
        self.running = False

    def _tick(self):
        now = time.perf_counter()
        for s in list(self.sessions.values()):
            p = self.world.players.get(s.id)
            if p is None:
                continue
            for seq in sorted(s.pending):
                if seq <= s.last_processed:
                    continue
                self.world.apply_input(p, s.pending[seq])
                s.last_processed = seq
                s.inputs_applied += 1
                if self.metrics:
                    self.metrics.on_input_applied(s.name, seq)
            s.pending.clear()
        self.world.step()
        if self.world.tick % SNAPSHOT_EVERY == 0:
            if self.metrics:
                self.metrics.on_snapshot_generated(self.world.tick)
            state_players = [{"id": p.id, "name": p.name, "x": p.x, "y": p.y, "score": p.score,
                              "dash": p.dash_ticks > 0} for p in self.world.players.values()]
            state_orbs = [[o.id, o.x, o.y] for o in self.world.orbs.values()]
            for s in list(self.sessions.values()):
                self._send(s, {"t": "state", "tick": self.world.tick, "lp": s.last_processed,
                               "players": state_players, "orbs": state_orbs}, SNAPSHOT_INTERVAL)


def main():
    ap = argparse.ArgumentParser(description="Baseline TCP/JSON game server")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5001)
    ap.add_argument("--delay", type=float, default=0.0)
    ap.add_argument("--jitter", type=float, default=0.0)
    ap.add_argument("--loss", type=float, default=0.0)
    a = ap.parse_args()
    netem = NetEm(a.delay, a.jitter, a.loss / 100.0) if (a.delay or a.jitter or a.loss) else None
    srv = TcpGameServer(netem=netem, log=print)
    try:
        asyncio.run(srv.run(a.host, a.port))
    except KeyboardInterrupt:
        print("server stopped")


if __name__ == "__main__":
    main()
