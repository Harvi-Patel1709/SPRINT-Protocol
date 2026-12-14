"""
sprint/packet.py  --  The SPRINT wire header.

Every SPRINT datagram (both directions) starts with this 12-byte header:

     0                   1                   2                   3
     0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1
    +---------------+-------+-------+-------------------------------+
    |  MAGIC 'S'    |  VER  | TYPE  |        SEQUENCE (16 bit)      |
    +---------------+-------+-------+-------------------------------+
    |         ACK (16 bit)          |     ACK BITFIELD (32 bit)     |
    +-------------------------------+                               |
    |     (ack bitfield cont.)      |         TICK (16 bit)         |
    +-------------------------------+-------------------------------+

    MAGIC        0x53 ('S') - lets a receiver reject foreign packets instantly.
    VER/TYPE     high nibble = protocol version (1), low nibble = PacketType.
    SEQUENCE     sender's own packet counter (wraps at 65535).
    ACK          the highest SEQUENCE this sender has received from its peer.
    ACK BITFIELD bit i set  ==>  packet (ACK - 1 - i) was also received.
                 Together ACK + bitfield acknowledge 33 packets in 6 bytes,
                 so acknowledgements ride for free inside every packet
                 and no dedicated ACK packets are ever needed.
    TICK         sender's game tick (server tick in snapshots, client tick in inputs).

Everything is big-endian ("network byte order") exactly like TCP/IP headers.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from enum import IntEnum

MAGIC = 0x53          # ASCII 'S' for SPRINT
VERSION = 1
HEADER_FMT = "!BBHHIH"  # magic, ver|type, seq, ack, ack_bits, tick
HEADER_SIZE = struct.calcsize(HEADER_FMT)  # == 12 bytes
assert HEADER_SIZE == 12


class PacketType(IntEnum):
    CONNECT = 0      # client -> server : "let me in", carries player name
    ACCEPT = 1       # server -> client : "you are player #N", carries game constants
    INPUT = 2        # client -> server : redundant block of the last K inputs
    SNAPSHOT = 3     # server -> client : delta-compressed world state (+ reliable events)
    PING = 4         # either direction : keep-alive / pure ack carrier
    DISCONNECT = 5   # either direction : graceful leave
    EVENT = 6        # either direction : reliable events only (no state)


@dataclass
class Header:
    ptype: int
    seq: int
    ack: int
    ack_bits: int
    tick: int = 0

    def pack(self) -> bytes:
        return struct.pack(
            HEADER_FMT,
            MAGIC,
            (VERSION << 4) | (self.ptype & 0x0F),
            self.seq & 0xFFFF,
            self.ack & 0xFFFF,
            self.ack_bits & 0xFFFFFFFF,
            self.tick & 0xFFFF,
        )

    @staticmethod
    def unpack(data: bytes) -> "Header":
        if len(data) < HEADER_SIZE:
            raise ValueError("packet too short")
        magic, vt, seq, ack, ack_bits, tick = struct.unpack_from(HEADER_FMT, data, 0)
        if magic != MAGIC:
            raise ValueError("bad magic byte (not a SPRINT packet)")
        if (vt >> 4) != VERSION:
            raise ValueError(f"unsupported SPRINT version {vt >> 4}")
        return Header(ptype=vt & 0x0F, seq=seq, ack=ack, ack_bits=ack_bits, tick=tick)


# ---------------------------------------------------------------------------
# 16-bit sequence arithmetic that survives wrap-around (65535 -> 0).
# ---------------------------------------------------------------------------
def seq_gt(a: int, b: int) -> bool:
    """True if sequence a is 'newer' than b, handling wrap-around."""
    a &= 0xFFFF
    b &= 0xFFFF
    return ((a > b) and (a - b <= 32768)) or ((a < b) and (b - a > 32768))


def seq_diff(a: int, b: int) -> int:
    """Signed distance a - b in sequence space (-32768 .. 32767)."""
    d = (a - b) & 0xFFFF
    return d - 65536 if d >= 32768 else d


def hexdump(data: bytes, width: int = 16) -> str:
    """Wireshark-style hex dump used by the demo tools."""
    lines = []
    for off in range(0, len(data), width):
        chunk = data[off:off + width]
        hexpart = " ".join(f"{b:02x}" for b in chunk)
        asc = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        lines.append(f"{off:04x}  {hexpart:<{width * 3}} {asc}")
    return "\n".join(lines)


def describe_header(h: Header) -> str:
    """One-line human readable header decode (used in traces / demos)."""
    bits = f"{h.ack_bits:032b}"
    return (f"type={PacketType(h.ptype).name:<10} seq={h.seq:<5} ack={h.ack:<5} "
            f"ack_bits={bits} tick={h.tick}")
