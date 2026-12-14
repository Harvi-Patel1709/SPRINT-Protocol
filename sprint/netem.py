"""
sprint/netem.py  --  A tiny user-space "bad network" so experiments are
reproducible on any OS without root (Linux users can instead use the real
kernel emulator: see tools/linux_netem.sh).

Every outgoing message passes through NetEm, which

  * DROPS it with probability `loss` (random, or bursty Gilbert-Elliott),
  * DELAYS it by `delay_ms` +/- Gaussian `jitter_ms`,
  * for UDP simply hands the datagram to the real socket when its time comes
    (real bytes still cross the loopback interface - Wireshark sees them),
  * for TCP additionally reproduces TCP's *semantics*: in-order delivery and
    head-of-line blocking.  A "lost" segment is delivered late by the
    fast-retransmit recovery time (1 RTT + 3 segment intervals - the optimistic
    case for TCP) and every later segment queues behind it, exactly as a real
    receiver's TCP would hold data until the gap is filled.

The kernel hides loss from a TCP application, so a user-space program cannot
drop real TCP segments; modelling the recovery delay is the honest alternative
and is documented in docs/PROTOCOL_SPEC.md.
"""
from __future__ import annotations

import asyncio
import random
from typing import Optional


class NetEm:
    def __init__(self, delay_ms: float = 0.0, jitter_ms: float = 0.0, loss: float = 0.0,
                 seed: Optional[int] = None, burst_len: float = 0.0):
        self.delay = delay_ms / 1000.0
        self.jitter = jitter_ms / 1000.0
        self.loss = loss                    # 0.0 .. 1.0  (fraction, not percent)
        self.burst_len = burst_len          # >0 => Gilbert-Elliott bursty loss, mean burst length
        self.rng = random.Random(seed)
        self._bad_state = False
        self.sent = 0
        self.dropped = 0
        self.bytes = 0
        self._stream_release = 0.0          # TCP: time the previous segment was released

    # ---------------------------------------------------------------- model
    def _drop(self) -> bool:
        if self.loss <= 0:
            return False
        if self.burst_len <= 0:
            return self.rng.random() < self.loss
        # Gilbert-Elliott: good <-> bad; lose everything in bad state
        p_gb = self.loss / (self.burst_len * (1 - self.loss)) if self.loss < 1 else 1.0
        p_bg = 1.0 / self.burst_len
        if self._bad_state:
            if self.rng.random() < p_bg:
                self._bad_state = False
        else:
            if self.rng.random() < p_gb:
                self._bad_state = True
        return self._bad_state

    def should_drop(self) -> bool:
        """Public alias of the loss model (one call per packet)."""
        return self._drop()

    def _one_way(self) -> float:
        d = self.delay + (self.rng.gauss(0.0, self.jitter) if self.jitter > 0 else 0.0)
        return max(0.0, d)

    # ------------------------------------------------------------------ UDP
    def udp_sendto(self, transport: asyncio.DatagramTransport, data: bytes, addr) -> bool:
        """Drop or delay a datagram.  Returns True if it will be delivered."""
        self.bytes += len(data)
        if self._drop():
            self.dropped += 1
            return False
        self.sent += 1
        delay = self._one_way()
        if delay <= 0:
            transport.sendto(data, addr)
        else:
            asyncio.get_running_loop().call_later(delay, self._udp_deliver, transport, data, addr)
        return True

    @staticmethod
    def _udp_deliver(transport, data, addr):
        if not transport.is_closing():
            transport.sendto(data, addr)

    # ------------------------------------------------------------------ TCP
    def tcp_write(self, writer: asyncio.StreamWriter, data: bytes, segment_interval: float) -> None:
        """Delay a stream segment with TCP semantics (ordered, HOL blocking)."""
        loop = asyncio.get_running_loop()
        now = loop.time()
        self.bytes += len(data)
        release = now + self._one_way()
        if self._drop():
            self.dropped += 1
            # fast retransmit: 3 dup-acks (3 later segments) + one RTT for the resend
            release += 2 * self.delay + 3 * segment_interval
        self.sent += 1
        release = max(release, self._stream_release)   # in-order delivery
        self._stream_release = release
        loop.call_at(release, self._tcp_deliver, writer, data)

    @staticmethod
    def _tcp_deliver(writer, data):
        if not writer.is_closing():
            try:
                writer.write(data)
            except Exception:
                pass

    # -------------------------------------------------------------- reports
    def describe(self) -> str:
        kind = f"bursty(mean {self.burst_len:.0f})" if self.burst_len > 0 else "random"
        return (f"one-way delay {self.delay * 1000:.0f} ms  jitter +/-{self.jitter * 1000:.0f} ms  "
                f"loss {self.loss * 100:.1f}% {kind}")
