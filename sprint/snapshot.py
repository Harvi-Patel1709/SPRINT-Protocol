"""
sprint/snapshot.py  --  Wire encoding of the two hot payloads.

SNAPSHOT body (server -> client), sent 30x per second:

    last_processed_input(2)  highest input seq of THIS client the server applied
    baseline_tick(2)         tick of the snapshot this delta is relative to
                             (0xFFFF = this is a FULL snapshot)
    n_players(1)
      { id(1) mask(1) [x(2)] [y(2)] [score(2)] [flags(1)] }   only CHANGED players,
                                                              only CHANGED fields
    n_removed(1) { id(1) }                                    players that left
    n_orbs(1)  { id(1) x(2) y(2) }                            only orbs that moved
    reliable block (see reliability.py)

The baseline is the newest snapshot the client has *acknowledged* (we know that
from the ack bitfield), so the client is guaranteed to own it and can rebuild
the full world by applying the delta.  A typical delta is 10-30 bytes versus
~90 bytes for a full binary snapshot and ~450 bytes for the JSON baseline.

INPUT body (client -> server), sent 60x per second:

    count K(1)  first_seq(2)  { buttons(1) } * K

The last K inputs are repeated in every packet ("redundant input").  If a
packet is lost, the next one that arrives still carries the missing inputs,
so a loss costs ~16 ms instead of a full retransmission round-trip.
"""
from __future__ import annotations

import struct
from typing import Dict, List, Optional, Tuple

from .game import Orb, Player, World

FULL = 0xFFFF
M_X, M_Y, M_SCORE, M_FLAGS = 1, 2, 4, 8
M_ALL = M_X | M_Y | M_SCORE | M_FLAGS


# ------------------------------------------------------------------ encode
def encode_snapshot(cur: World, base: Optional[World], base_tick: int, last_processed: int) -> bytes:
    out = bytearray(struct.pack("!HH", last_processed & 0xFFFF, base_tick if base is not None else FULL))
    # --- players
    changed: List[Tuple[Player, int]] = []
    for pid, p in cur.players.items():
        bp = base.players.get(pid) if base is not None else None
        if bp is None:
            mask = M_ALL
        else:
            mask = 0
            if p.x != bp.x:
                mask |= M_X
            if p.y != bp.y:
                mask |= M_Y
            if p.score != bp.score:
                mask |= M_SCORE
            if p.flags != bp.flags:
                mask |= M_FLAGS
        if mask:
            changed.append((p, mask))
    out.append(len(changed))
    for p, mask in changed:
        out += bytes([p.id, mask])
        if mask & M_X:
            out += struct.pack("!H", p.x)
        if mask & M_Y:
            out += struct.pack("!H", p.y)
        if mask & M_SCORE:
            out += struct.pack("!H", p.score)
        if mask & M_FLAGS:
            out.append(p.flags)
    # --- removed players
    removed = [pid for pid in (base.players if base is not None else {}) if pid not in cur.players]
    out.append(len(removed))
    out += bytes(removed)
    # --- orbs
    orbs = [o for oid, o in cur.orbs.items()
            if base is None or oid not in base.orbs
            or (o.x, o.y) != (base.orbs[oid].x, base.orbs[oid].y)]
    out.append(len(orbs))
    for o in orbs:
        out += struct.pack("!BHH", o.id, o.x, o.y)
    return bytes(out)


# ------------------------------------------------------------------ decode
def decode_snapshot(buf: bytes, off: int, tick: int, history: Dict[int, World]) -> Tuple[Optional[World], int, int, int]:
    """Returns (world, last_processed, base_tick, new_offset).  world is None if
    the required baseline is not in `history` (packet must be ignored)."""
    last_processed, base_tick = struct.unpack_from("!HH", buf, off)
    off += 4
    if base_tick == FULL:
        w = World(tick=tick)
    else:
        base = history.get(base_tick)
        if base is None:
            return None, last_processed, base_tick, off     # cannot apply delta
        w = base.freeze()
        w.tick = tick
    n = buf[off]
    off += 1
    for _ in range(n):
        pid, mask = buf[off], buf[off + 1]
        off += 2
        p = w.players.get(pid)
        if p is None:
            p = Player(pid)
            w.players[pid] = p
        if mask & M_X:
            p.x = struct.unpack_from("!H", buf, off)[0]
            off += 2
        if mask & M_Y:
            p.y = struct.unpack_from("!H", buf, off)[0]
            off += 2
        if mask & M_SCORE:
            p.score = struct.unpack_from("!H", buf, off)[0]
            off += 2
        if mask & M_FLAGS:
            p.dash_ticks = 1 if buf[off] & 1 else 0
            off += 1
    n = buf[off]
    off += 1
    for _ in range(n):
        w.players.pop(buf[off], None)
        off += 1
    n = buf[off]
    off += 1
    for _ in range(n):
        oid, x, y = struct.unpack_from("!BHH", buf, off)
        off += 5
        w.orbs[oid] = Orb(oid, x, y)
    return w, last_processed, base_tick, off


# ------------------------------------------------------------- input block
def encode_inputs(first_seq: int, buttons: List[int]) -> bytes:
    return struct.pack("!BH", len(buttons), first_seq & 0xFFFF) + bytes(buttons)


def decode_inputs(buf: bytes, off: int) -> Tuple[int, List[int], int]:
    k, first = struct.unpack_from("!BH", buf, off)
    off += 3
    return first, list(buf[off:off + k]), off + k
