"""
sprint/reliability.py  --  One `Channel` object per peer, used identically by
client and server.  It gives SPRINT the three things TCP gives - acknowledgement,
RTT measurement and (selective) reliability - WITHOUT TCP's costs:

  * Acks are piggybacked in every header (ACK + 32-bit bitfield) so a peer
    learns the fate of its last 33 packets from *any* packet it receives.
  * RTT is measured from those acks (send time of a packet -> time its ack
    arrives) and smoothed exactly like RFC 6298 (SRTT / RTTVAR).
  * Packet loss is measured continuously: a packet that has fallen out of the
    peer's 33-packet ack window without being acknowledged is counted as lost.
    This number drives the adaptive input redundancy (see client.py).
  * Reliable messages (events such as "orb collected", "player joined") are
    attached to outgoing packets until an ack proves they arrived.  Nothing
    else is retransmitted - fresh state always beats stale state in a game.
"""
from __future__ import annotations

import time
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

from .packet import Header, seq_diff, seq_gt

ACK_WINDOW = 33            # ack + 32 bitfield bits
MAX_RELIABLE_PER_PACKET = 16
SENT_HISTORY = 256


@dataclass
class SentRecord:
    time: float
    msg_ids: List[int] = field(default_factory=list)


class Channel:
    def __init__(self, now: Callable[[], float] = time.perf_counter, loss_window: int = 100):
        self.now = now
        # --- outgoing sequence bookkeeping
        self.local_seq = 0
        self.sent: "OrderedDict[int, SentRecord]" = OrderedDict()
        # --- incoming sequence bookkeeping
        self.remote_seq: Optional[int] = None
        self.recv_window: set = set()
        # --- measurements
        self.srtt: Optional[float] = None
        self.rttvar: Optional[float] = None
        self.outcomes: deque = deque(maxlen=loss_window)   # 1 = acked, 0 = lost
        self.loss_est = 0.0
        # burst tracking: length of the run of consecutive sequence numbers lost
        self.loss_runs: deque = deque(maxlen=40)           # run length at each of the last 40 loss events
        self._last_lost: Optional[int] = None
        self._cur_run = 0
        self.packets_sent = 0
        self.packets_received = 0
        self.packets_lost = 0
        self.duplicates = 0
        self.last_recv_time: Optional[float] = None
        # --- reliable messaging
        self.next_msg_id = 0
        self.pending: "OrderedDict[int, bytes]" = OrderedDict()   # unacked outgoing
        self.next_expected = 0
        self.inbuf: dict = {}

    # ------------------------------------------------------------------ send
    def _ack_fields(self) -> Tuple[int, int]:
        if self.remote_seq is None:
            return 0, 0
        bits = 0
        for i in range(32):
            if ((self.remote_seq - 1 - i) & 0xFFFF) in self.recv_window:
                bits |= (1 << i)
        return self.remote_seq, bits

    def make_header(self, ptype: int, tick: int = 0) -> Header:
        """Allocate the next sequence number and build a header that also
        acknowledges everything we have received so far."""
        ack, bits = self._ack_fields()
        h = Header(ptype=ptype, seq=self.local_seq, ack=ack, ack_bits=bits, tick=tick & 0xFFFF)
        self.sent[self.local_seq] = SentRecord(self.now())
        while len(self.sent) > SENT_HISTORY:
            self.sent.popitem(last=False)
        self.local_seq = (self.local_seq + 1) & 0xFFFF
        self.packets_sent += 1
        return h

    # --------------------------------------------------------------- receive
    def on_receive(self, h: Header, acknowledge: bool = True) -> Optional[List[int]]:
        """Process an incoming header.  Returns None for duplicates / stale
        packets the caller should ignore, otherwise the list of OUR packet
        sequence numbers this header newly acknowledges.

        If acknowledge=False the packet is NOT added to our ack window yet;
        call acknowledge(seq) once the payload was successfully decoded
        (a delta snapshot must never be acked unless it could be applied)."""
        now = self.now()
        self.last_recv_time = now
        if self.remote_seq is not None and not seq_gt(h.seq, self.remote_seq):
            if h.seq in self.recv_window:
                self.duplicates += 1
                return None
            if seq_diff(self.remote_seq, h.seq) >= 64:
                return None                   # hopelessly old, ignore
        self.packets_received += 1
        if acknowledge:
            self.acknowledge(h.seq)

        # ---- which of OUR packets does this header acknowledge?
        newly_acked = []
        candidates = [h.ack] + [((h.ack - 1 - i) & 0xFFFF) for i in range(32) if (h.ack_bits >> i) & 1]
        for s in candidates:
            rec = self.sent.pop(s, None)
            if rec is not None:
                newly_acked.append((s, rec))
        if newly_acked:
            # RTT sample from the most recently sent acked packet (least queueing)
            newest = max(newly_acked, key=lambda x: x[1].time)
            self._rtt_sample(now - newest[1].time)
            for s, rec in newly_acked:
                self.outcomes.append(1)
                for mid in rec.msg_ids:
                    self.pending.pop(mid, None)
        # ---- packets that dropped out of the ack window unacked are lost
        for s in list(self.sent.keys()):
            if seq_diff(h.ack, s) >= ACK_WINDOW:
                del self.sent[s]
                self.outcomes.append(0)
                self.packets_lost += 1
                if self._last_lost is not None and s == ((self._last_lost + 1) & 0xFFFF):
                    self._cur_run += 1
                else:
                    self._cur_run = 1
                self._last_lost = s
                self.loss_runs.append(self._cur_run)
        if self.outcomes:
            self.loss_est = 1.0 - (sum(self.outcomes) / len(self.outcomes))
        return [s for s, _ in newly_acked]

    def acknowledge(self, seq: int) -> None:
        """Record `seq` as received so our next header acknowledges it."""
        if self.remote_seq is None or seq_gt(seq, self.remote_seq):
            self.remote_seq = seq
        self.recv_window.add(seq)
        if len(self.recv_window) > 128:
            self.recv_window = {s for s in self.recv_window if seq_diff(self.remote_seq, s) < 64}

    def _rtt_sample(self, r: float) -> None:
        if self.srtt is None:
            self.srtt, self.rttvar = r, r / 2
        else:                                   # RFC 6298
            self.rttvar = 0.75 * self.rttvar + 0.25 * abs(self.srtt - r)
            self.srtt = 0.875 * self.srtt + 0.125 * r

    # ------------------------------------------------------------- reliable
    def queue_reliable(self, data: bytes) -> int:
        mid = self.next_msg_id
        self.next_msg_id = (self.next_msg_id + 1) & 0xFFFF
        self.pending[mid] = data
        return mid

    def attach_reliable(self, header: Header) -> List[Tuple[int, bytes]]:
        """Return the reliable messages to carry in the packet whose header
        was just made, and remember which packet carries them."""
        items = list(self.pending.items())[:MAX_RELIABLE_PER_PACKET]
        rec = self.sent.get(header.seq)
        if rec is not None:
            rec.msg_ids = [mid for mid, _ in items]
        return items

    def accept_reliable(self, items: List[Tuple[int, bytes]]) -> List[bytes]:
        """De-duplicate and re-order incoming reliable messages; returns the
        messages that are now deliverable, in order."""
        for mid, data in items:
            if mid == self.next_expected or seq_gt(mid, self.next_expected):
                self.inbuf[mid] = data
        out = []
        while self.next_expected in self.inbuf:
            out.append(self.inbuf.pop(self.next_expected))
            self.next_expected = (self.next_expected + 1) & 0xFFFF
        return out

    # ------------------------------------------------------------ helpers
    @property
    def longest_loss_run(self) -> int:
        """Longest run of consecutive packets lost among the last 40 loss events."""
        return max(self.loss_runs) if self.loss_runs else 0

    @property
    def mean_loss_run(self) -> float:
        """Mean burst length among the last 40 loss events (1.0 = losses are isolated)."""
        return (sum(self.loss_runs) / len(self.loss_runs)) if self.loss_runs else 1.0

    @property
    def rtt_ms(self) -> float:
        return (self.srtt or 0.0) * 1000.0

    @property
    def jitter_ms(self) -> float:
        return (self.rttvar or 0.0) * 1000.0


# --------------------------------------------------------------------------
# Wire helpers for the reliable block that terminates most payloads:
#     count(1) { msg_id(2) len(1) data(len) } * count
# --------------------------------------------------------------------------
def encode_reliable_block(items: List[Tuple[int, bytes]]) -> bytes:
    out = bytearray([len(items)])
    for mid, data in items:
        out += mid.to_bytes(2, "big") + bytes([len(data)]) + data
    return bytes(out)


def decode_reliable_block(buf: bytes, off: int) -> Tuple[List[Tuple[int, bytes]], int]:
    if off >= len(buf):
        return [], off
    n = buf[off]
    off += 1
    items = []
    for _ in range(n):
        mid = int.from_bytes(buf[off:off + 2], "big")
        ln = buf[off + 2]
        items.append((mid, bytes(buf[off + 3:off + 3 + ln])))
        off += 3 + ln
    return items, off
