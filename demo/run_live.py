"""
demo/run_live.py  --  One-command live demonstration.

    python -m demo.run_live [--delay 50 --jitter 5 --loss 8 --seconds 8]

Starts a SPRINT server and two bot players over REAL UDP sockets on
127.0.0.1 (you can watch them in Wireshark: filter  udp.port == 5000 ),
passes every packet through the bad-network emulator, and prints:

  1. the anatomy of the first packets of each type, byte by byte
  2. a status line every second: RTT, jitter, measured loss, K, prediction error
  3. a final report comparing what was sent with what got through
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sprint.client import SprintClient          # noqa: E402
from sprint.netem import NetEm                  # noqa: E402
from sprint.packet import Header, PacketType    # noqa: E402
from sprint.server import SprintServer          # noqa: E402
from tools.decode import explain                # noqa: E402


class Tap:
    """Collect the first packet of every type in each direction for the anatomy print-out."""

    def __init__(self):
        self.seen = {}
        self.wanted = 5

    def wrap(self, netem: NetEm, tag: str):
        orig = netem.udp_sendto

        def tapped(transport, data, addr):
            key = (tag, Header.unpack(data).ptype)
            if key not in self.seen and len(self.seen) < 12:
                self.seen[key] = bytes(data)
            return orig(transport, data, addr)
        netem.udp_sendto = tapped
        return netem


async def main_async(a):
    print("=" * 78)
    print(" SPRINT live demo  -  emulated network:", NetEm(a.delay, a.jitter, a.loss / 100).describe())
    print("=" * 78)
    tap = Tap()
    srv = SprintServer(netem=tap.wrap(NetEm(a.delay, a.jitter, a.loss / 100, seed=1), "server"), log=print, seed=3)
    st = asyncio.create_task(srv.run(port=a.port))
    await asyncio.sleep(0.1)
    names = ["Harvi", "Bot"]
    clients = [SprintClient(n, netem=tap.wrap(NetEm(a.delay, a.jitter, a.loss / 100, seed=10 + i), n),
                            log=print, seed=i) for i, n in enumerate(names)]
    tasks = [asyncio.create_task(c.run(port=a.port, duration=a.seconds)) for c in clients]
    printed = False
    for sec in range(int(a.seconds)):
        await asyncio.sleep(1.0)
        if not printed and sec >= 1:
            printed = True
            print("\n--- PACKET ANATOMY (first packet of each kind, captured from the socket) ---")
            order = [("Harvi", PacketType.CONNECT), ("server", PacketType.ACCEPT),
                     ("Harvi", PacketType.INPUT), ("server", PacketType.SNAPSHOT)]
            for key in order:
                if key in tap.seen:
                    print(f"\n[{key[0]} -> {'server' if key[0] != 'server' else 'client'}]")
                    print(explain(tap.seen[key]))
            print("\n--- LIVE STATUS (one line per second) ---")
        for c in clients:
            if c.connected:
                print(c.status_line())
                for e in list(c.events):
                    print(f"      event: {e}")
                c.events.clear()
    await asyncio.gather(*tasks)
    await asyncio.sleep(0.2)
    srv.stop()
    await st
    print("\n--- FINAL REPORT ---")
    for c in clients:
        ne = c.netem
        print(f"{c.name:<6}: sent {ne.sent + ne.dropped} input packets, network dropped {ne.dropped} "
              f"({100.0 * ne.dropped / max(1, ne.sent + ne.dropped):.1f}%); client's own loss estimate "
              f"{c.channel.loss_est * 100:.1f}%  -> chose K={c.K};  RTT {c.channel.rtt_ms:.1f} ms; "
              f"snapshots decoded {c.snapshots_received}, undecodable {c.undecodable}")
    for s in srv.sessions.values():
        pass
    print(f"server: received {srv.packets_received} packets, sent {srv.packets_sent}, "
          f"downlink dropped {srv.netem.dropped}; players applied inputs = "
          + ", ".join(f"{p.name}:{p.last_input_seq + 1}" for p in srv.world.players.values()))
    print("scores:", ", ".join(f"{p.name}={p.score}" for p in srv.world.players.values()))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=5000)
    ap.add_argument("--delay", type=float, default=50.0, help="one-way delay ms")
    ap.add_argument("--jitter", type=float, default=5.0)
    ap.add_argument("--loss", type=float, default=8.0, help="loss percent")
    ap.add_argument("--seconds", type=float, default=8.0)
    a = ap.parse_args()
    asyncio.run(main_async(a))


if __name__ == "__main__":
    main()
