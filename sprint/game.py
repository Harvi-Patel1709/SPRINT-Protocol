"""
sprint/game.py  --  "Orb Rush": the tiny multiplayer game used to exercise the
protocol.  Players race around a 2-D arena collecting glowing orbs; touching an
orb scores a point and the orb re-spawns somewhere else.  A DASH button gives a
short burst of speed with a cool-down.

Everything here is *integer* arithmetic and fully deterministic, which matters:
the client runs exactly the same code as the server to PREDICT its own movement
before the server confirms it, so both must agree bit-for-bit.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

ARENA_W, ARENA_H = 1000, 600
TICK_RATE = 60            # simulation ticks per second (both server and client)
SNAPSHOT_EVERY = 2        # server sends a snapshot every 2 ticks  => 30 Hz
PLAYER_SPEED = 5          # units per tick (300 units/s)
DASH_SPEED = 14
DASH_TICKS = 10
DASH_COOLDOWN = 60
PICKUP_DIST = 26          # distance at which an orb is collected
N_ORBS = 6
MAX_PLAYERS = 32
PLAYER_RADIUS = 14

# input button bits (one byte per input on the wire)
BTN_UP, BTN_DOWN, BTN_LEFT, BTN_RIGHT, BTN_DASH = 1, 2, 4, 8, 16

# player flag bits (one byte in snapshots)
FLAG_DASHING = 1

# reliable event types
EV_PLAYER_JOINED = 1     # id(1) name(len)
EV_PLAYER_LEFT = 2       # id(1)
EV_ORB_COLLECTED = 3     # player_id(1) orb_id(1) new_score(2)
EV_CHAT = 4              # id(1) text

PLAYER_COLORS = [
    (0x1A, 0xBC, 0x9C), (0xE7, 0x4C, 0x3C), (0xF3, 0x9C, 0x12), (0x9B, 0x59, 0xB6),
    (0x34, 0x98, 0xDB), (0x2E, 0xCC, 0x71), (0xE9, 0x1E, 0x63), (0xF1, 0xC4, 0x0F),
]


@dataclass
class Player:
    id: int
    name: str = ""
    x: int = ARENA_W // 2
    y: int = ARENA_H // 2
    score: int = 0
    dash_ticks: int = 0          # ticks of dash remaining
    cooldown: int = 0            # ticks until dash allowed again
    last_input_seq: int = -1     # highest input sequence applied by the server

    @property
    def flags(self) -> int:
        return FLAG_DASHING if self.dash_ticks > 0 else 0

    def copy(self) -> "Player":
        return Player(self.id, self.name, self.x, self.y, self.score,
                      self.dash_ticks, self.cooldown, self.last_input_seq)


@dataclass
class Orb:
    id: int
    x: int
    y: int


@dataclass
class World:
    players: Dict[int, Player] = field(default_factory=dict)
    orbs: Dict[int, Orb] = field(default_factory=dict)
    tick: int = 0
    rng: random.Random = field(default_factory=lambda: random.Random(42))

    # ---------------------------------------------------------------- setup
    def spawn_orbs(self) -> None:
        for i in range(N_ORBS):
            self.orbs[i] = Orb(i, *self._random_pos())

    def _random_pos(self) -> Tuple[int, int]:
        return self.rng.randint(40, ARENA_W - 40), self.rng.randint(40, ARENA_H - 40)

    def add_player(self, pid: int, name: str) -> Player:
        p = Player(pid, name, x=100 + (pid * 120) % (ARENA_W - 200), y=100 + (pid * 90) % (ARENA_H - 200))
        self.players[pid] = p
        return p

    # ---------------------------------------------------------------- rules
    @staticmethod
    def apply_input(p: Player, buttons: int) -> None:
        """Move ONE player for ONE tick according to the pressed buttons.
        Pure function of (player, buttons): used for server simulation AND
        client-side prediction, so keep it deterministic."""
        if (buttons & BTN_DASH) and p.cooldown == 0 and p.dash_ticks == 0:
            p.dash_ticks = DASH_TICKS
            p.cooldown = DASH_COOLDOWN
        speed = DASH_SPEED if p.dash_ticks > 0 else PLAYER_SPEED
        dx = ((buttons >> 3) & 1) - ((buttons >> 2) & 1)     # right - left
        dy = ((buttons >> 1) & 1) - (buttons & 1)             # down - up
        p.x = min(max(p.x + dx * speed, PLAYER_RADIUS), ARENA_W - PLAYER_RADIUS)
        p.y = min(max(p.y + dy * speed, PLAYER_RADIUS), ARENA_H - PLAYER_RADIUS)
        if p.dash_ticks > 0:
            p.dash_ticks -= 1
        elif p.cooldown > 0:
            p.cooldown -= 1

    def step(self) -> List[Tuple[int, bytes]]:
        """Advance world one tick: orb pick-ups.  Returns reliable events."""
        self.tick = (self.tick + 1) & 0xFFFF
        events: List[Tuple[int, bytes]] = []
        for p in self.players.values():
            for orb in list(self.orbs.values()):
                if abs(p.x - orb.x) <= PICKUP_DIST and abs(p.y - orb.y) <= PICKUP_DIST:
                    p.score += 1
                    orb.x, orb.y = self._random_pos()
                    events.append((EV_ORB_COLLECTED,
                                   bytes([p.id, orb.id]) + p.score.to_bytes(2, "big")))
        return events

    # ------------------------------------------------------------- snapshot
    def freeze(self) -> "World":
        """Cheap immutable-ish copy used for delta baselines and interpolation."""
        w = World(tick=self.tick, rng=self.rng)
        w.players = {pid: p.copy() for pid, p in self.players.items()}
        w.orbs = {oid: Orb(o.id, o.x, o.y) for oid, o in self.orbs.items()}
        return w


def nearest_orb(w: World, x: int, y: int) -> Optional[Orb]:
    best, bd = None, None
    for o in w.orbs.values():
        d = abs(o.x - x) + abs(o.y - y)
        if bd is None or d < bd:
            best, bd = o, d
    return best


def bot_buttons(w: World, me: Player, rng: random.Random) -> int:
    """Very small AI: run to the nearest orb, dash occasionally."""
    o = nearest_orb(w, me.x, me.y)
    if o is None:
        return 0
    b = 0
    if o.x > me.x + 2:
        b |= BTN_RIGHT
    elif o.x < me.x - 2:
        b |= BTN_LEFT
    if o.y > me.y + 2:
        b |= BTN_DOWN
    elif o.y < me.y - 2:
        b |= BTN_UP
    if rng.random() < 0.02:
        b |= BTN_DASH
    return b
