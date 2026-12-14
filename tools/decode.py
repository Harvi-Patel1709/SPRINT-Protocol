"""
tools/decode.py  --  Explain a SPRINT packet byte by byte.

    python -m tools.decode 53 13 00 2a 00 51 ff ff ff ff 01 2c ...
    python -m tools.decode --hex "5313002a..."

Used by demo/run_live.py to print the "anatomy" of real packets it captured.
"""
from __future__ import annotations

import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sprint.packet import HEADER_SIZE, Header, PacketType   # noqa: E402
from sprint.snapshot import FULL, M_FLAGS, M_SCORE, M_X, M_Y   # noqa: E402


def _row(lines, off, raw: bytes, field: str, meaning: str):
    lines.append(f"  {off:04x}  {raw.hex(' '):<18} {field:<24} {meaning}")


def explain(data: bytes) -> str:
    lines = [f"SPRINT packet, {len(data)} bytes", "  off   bytes              field                    meaning",
             "  ----  -----------------  ------------------------ ----------------------------------------"]
    h = Header.unpack(data)
    _row(lines, 0, data[0:1], "magic", "'S' = this is a SPRINT packet")
    _row(lines, 1, data[1:2], "version | type", f"version {data[1] >> 4}, type {h.ptype} = {PacketType(h.ptype).name}")
    _row(lines, 2, data[2:4], "sequence", f"{h.seq}  (sender's packet counter)")
    _row(lines, 4, data[4:6], "ack", f"{h.ack}  (newest packet received from peer)")
    _row(lines, 6, data[6:10], "ack bitfield", f"{h.ack_bits:032b}  (1 = packet ack-1-i also received)")
    _row(lines, 10, data[10:12], "tick", f"{h.tick}  (sender's game tick)")
    off = HEADER_SIZE
    t = h.ptype
    if t == PacketType.CONNECT:
        n = data[off]
        _row(lines, off, data[off:off + 1], "name length", str(n))
        _row(lines, off + 1, data[off + 1:off + 1 + n], "name", repr(data[off + 1:off + 1 + n].decode("utf-8", "replace")))
        off += 1 + n
    elif t == PacketType.ACCEPT:
        pid, tr, se, w, hh = struct.unpack_from("!BBBHH", data, off)
        _row(lines, off, data[off:off + 1], "player id", str(pid))
        _row(lines, off + 1, data[off + 1:off + 2], "tick rate", f"{tr} Hz")
        _row(lines, off + 2, data[off + 2:off + 3], "snapshot every", f"{se} ticks  ({tr // se} Hz)")
        _row(lines, off + 3, data[off + 3:off + 5], "arena width", str(w))
        _row(lines, off + 5, data[off + 5:off + 7], "arena height", str(hh))
        off += 7
    elif t == PacketType.INPUT:
        k, first = struct.unpack_from("!BH", data, off)
        _row(lines, off, data[off:off + 1], "K (redundancy)", f"{k} inputs repeated in this packet")
        _row(lines, off + 1, data[off + 1:off + 3], "first input seq", str(first))
        off += 3
        names = {1: "UP", 2: "DOWN", 4: "LEFT", 8: "RIGHT", 16: "DASH"}
        for i in range(k):
            b = data[off]
            pressed = "+".join(n for bit, n in names.items() if b & bit) or "none"
            _row(lines, off, data[off:off + 1], f"input #{(first + i) & 0xFFFF}", f"buttons {b:05b} = {pressed}")
            off += 1
    elif t == PacketType.SNAPSHOT:
        lp, base = struct.unpack_from("!HH", data, off)
        _row(lines, off, data[off:off + 2], "last processed input", "none" if lp == FULL else str(lp))
        _row(lines, off + 2, data[off + 2:off + 4], "baseline tick", "FULL snapshot" if base == FULL else f"delta vs tick {base}")
        off += 4
        n = data[off]
        _row(lines, off, data[off:off + 1], "changed players", str(n))
        off += 1
        for _ in range(n):
            pid, mask = data[off], data[off + 1]
            _row(lines, off, data[off:off + 2], "  player id, mask", f"player {pid}, fields {mask:04b}")
            off += 2
            for bit, nm, fmt in ((M_X, "x", "!H"), (M_Y, "y", "!H"), (M_SCORE, "score", "!H")):
                if mask & bit:
                    v = struct.unpack_from(fmt, data, off)[0]
                    _row(lines, off, data[off:off + 2], f"    {nm}", str(v))
                    off += 2
            if mask & M_FLAGS:
                _row(lines, off, data[off:off + 1], "    flags", f"{data[off]:08b} (bit0 = dashing)")
                off += 1
        n = data[off]
        _row(lines, off, data[off:off + 1], "removed players", str(n))
        off += 1 + n
        n = data[off]
        _row(lines, off, data[off:off + 1], "changed orbs", str(n))
        off += 1
        for _ in range(n):
            oid, x, y = struct.unpack_from("!BHH", data, off)
            _row(lines, off, data[off:off + 5], "  orb", f"id {oid} at ({x},{y})")
            off += 5
    if off < len(data):
        n = data[off]
        _row(lines, off, data[off:off + 1], "reliable events", str(n))
        off += 1
        for _ in range(n):
            mid = int.from_bytes(data[off:off + 2], "big")
            ln = data[off + 2]
            payload = data[off + 3:off + 3 + ln]
            ev = {1: "PLAYER_JOINED", 2: "PLAYER_LEFT", 3: "ORB_COLLECTED", 4: "CHAT"}.get(payload[0] if payload else 0, "?")
            _row(lines, off, data[off:off + 3 + ln], f"  msg #{mid}", f"{ev} {payload[1:].hex(' ')}")
            off += 3 + ln
    return "\n".join(lines)


def main():
    """Accepts one hex string ("5312..."), a --hex string, or space-separated bytes."""
    args = [a for a in sys.argv[1:] if a != "--hex"]
    if not args:
        print(__doc__)
        return
    raw = bytes.fromhex("".join(args).replace(" ", ""))
    print(explain(raw))


if __name__ == "__main__":
    main()
