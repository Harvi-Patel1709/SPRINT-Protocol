"""
demo/side_by_side.py  --  The "seeing is believing" demo.

    python -m demo.side_by_side [--delay 50 --jitter 5 --loss 5] [--seconds 6] [--headless]

Two complete games run in ONE process on the same emulated network:
  left  panel: the naive TCP/JSON baseline
  right panel: SPRINT
Both local players receive the *identical* scripted key presses at the same
instant (a bot plays the other slot).  What you see is the latency the player
feels: the SPRINT player moves the instant a key goes down, while the TCP
player only moves after the input has travelled to the server and the new
state has travelled back.  The hollow grey circle shows where the server last
said the local player was.

Frames are saved every 0.5 s to results/frames/ and stitched into
results/side_by_side_strip.png for the report/slides.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import time
from pathlib import Path

from baseline.tcp_client import TcpGameClient
from baseline.tcp_server import TcpGameServer
from sprint.client import SprintClient
from sprint.game import BTN_DASH, BTN_DOWN, BTN_LEFT, BTN_RIGHT, BTN_UP
from sprint.netem import NetEm
from sprint.server import SprintServer

RESULTS = Path(__file__).resolve().parent.parent / "results"

# the same key sequence for both players: (seconds from start, buttons)
SCRIPT = [(0.0, 0), (0.5, BTN_RIGHT), (1.1, BTN_RIGHT | BTN_DOWN), (1.6, BTN_DOWN),
          (1.9, BTN_LEFT | BTN_DASH), (2.2, BTN_LEFT), (3.0, BTN_UP), (3.6, BTN_UP | BTN_RIGHT),
          (4.2, BTN_RIGHT), (4.8, BTN_DOWN | BTN_DASH), (5.1, BTN_DOWN), (5.6, 0)]
SNAP_AFTER = 0.12    # save a frame this long after every key change: TCP has not caught up yet


class Script:
    def __init__(self):
        self.t0 = None
        self.buttons = 0

    def __call__(self, _client) -> int:
        if self.t0 is None:
            self.t0 = time.perf_counter()
        t = time.perf_counter() - self.t0
        b = 0
        for ts, buttons in SCRIPT:
            if t >= ts:
                b = buttons
        self.buttons = b
        return b


def button_text(b: int) -> str:
    names = [(BTN_UP, "UP"), (BTN_DOWN, "DOWN"), (BTN_LEFT, "LEFT"), (BTN_RIGHT, "RIGHT"), (BTN_DASH, "DASH")]
    s = "+".join(n for bit, n in names if b & bit)
    return s or "(no keys)"


async def main_async(a):
    if a.headless:
        os.environ["SDL_VIDEODRIVER"] = "dummy"
        os.environ["SDL_AUDIODRIVER"] = "dummy"
    import pygame
    from demo import render
    pygame.init()
    pw, ph = render.panel_size()
    gap = 16
    screen = pygame.display.set_mode((pw * 2 + gap, ph + 64))
    pygame.display.set_caption("TCP baseline (left)  vs  SPRINT (right) - identical keys, identical network")

    def ne(seed):
        return NetEm(a.delay, a.jitter, a.loss / 100.0, seed=seed)

    tcp_srv = TcpGameServer(netem=ne(1), seed=5)
    spr_srv = SprintServer(netem=ne(2), seed=5)
    t1 = asyncio.create_task(tcp_srv.run(port=a.port))
    t2 = asyncio.create_task(spr_srv.run(port=a.port + 1))
    await asyncio.sleep(0.1)
    script = Script()                              # ONE script shared by both local players
    script_tcp = script_spr = script
    tcp_me = TcpGameClient("You", netem=ne(3), input_source=script, seed=5)
    tcp_bot = TcpGameClient("Bot", netem=ne(4), seed=6)
    spr_me = SprintClient("You", netem=ne(5), input_source=script, seed=5)
    spr_bot = SprintClient("Bot", netem=ne(6), seed=6)
    dur = a.seconds
    tasks = [asyncio.create_task(c.run(port=p, duration=dur)) for c, p in ((tcp_me, a.port), (spr_me, a.port + 1))]
    await asyncio.sleep(0.3)                      # "You" joins first in both games -> same player id/colour
    tasks += [asyncio.create_task(c.run(port=p, duration=dur - 0.3)) for c, p in ((tcp_bot, a.port), (spr_bot, a.port + 1))]

    frames_dir = RESULTS / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    saved = []
    while not (tcp_me.connected and spr_me.connected):   # start the clock once both are in the game
        await asyncio.sleep(0.01)
    t_start = time.perf_counter()
    script.t0 = t_start
    snap_times = sorted({ts + SNAP_AFTER for ts, _ in SCRIPT if ts > 0} | {0.5 * k for k in range(1, int(dur * 2))})
    snap_i = 0
    while any(not t.done() for t in tasks):
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT:
                for c in (tcp_me, tcp_bot, spr_me, spr_bot):
                    c.stop()
        now = time.perf_counter()
        elapsed = now - t_start
        screen.fill(render.BG)
        # ---- TCP panel: the client can only draw what the server last told it
        tw = tcp_me.world
        tplayers = {p.id: (p.x, p.y, p.score, p.dash_ticks > 0) for p in tw.players.values()} if tw else {}
        tme = tcp_me.me
        hud_t = [f"RTT ~{tcp_me.rtt_ms:5.1f} ms   inputs sent {tcp_me.next_seq}   full JSON states {tcp_me.snapshots_received}",
                 f"keys now: {button_text(script_tcp.buttons)}   (player moves only after a round trip)"]
        render.draw_panel(screen, (0, 0), "TCP + JSON baseline", tplayers, tcp_me.names,
                          tw.orbs.values() if tw else [], tcp_me.my_id,
                          (tme.x, tme.y) if tme else None, None, hud_t, accent=render.RED)
        # ---- SPRINT panel: prediction + interpolation
        sp = render.interpolated_players(spr_me.snapshots, now)
        sme = spr_me.me
        if sme is not None:
            sp[spr_me.my_id] = (sme.x, sme.y, sme.score, sme.dash_ticks > 0)
        srv_me = spr_me.world.players.get(spr_me.my_id) if (spr_me.world and spr_me.my_id is not None) else None
        ch = spr_me.channel
        hud_s = [f"RTT {ch.rtt_ms:5.1f} ms   loss est {ch.loss_est * 100:4.1f}%   K={spr_me.K}   "
                 f"delta snapshots {spr_me.snapshots_received}   correction {spr_me.last_correction:.1f}u",
                 f"keys now: {button_text(script_spr.buttons)}   (player moves instantly, server confirms later)"]
        render.draw_panel(screen, (pw + gap, 0), "SPRINT", sp, spr_me.names,
                          spr_me.world.orbs.values() if spr_me.world else [], spr_me.my_id,
                          (sme.x, sme.y) if sme else None,
                          (srv_me.x, srv_me.y) if srv_me else None, hud_s)
        foot = (f"same emulated network for both: one-way delay {a.delay:.0f} ms, jitter {a.jitter:.0f} ms, "
                f"loss {a.loss:.0f}%   |   t = {elapsed:4.1f} s   |   hollow circle = last server-confirmed position")
        screen.blit(render.font(15).render(foot, True, render.WHITE), (12, ph + 20))
        pygame.display.flip()
        if snap_i < len(snap_times) and elapsed >= snap_times[snap_i]:
            snap_i += 1
            fn = frames_dir / f"side_by_side_{elapsed:05.2f}s.png"
            pygame.image.save(screen, str(fn))
            saved.append(fn)
        await asyncio.sleep(1 / 60)

    await asyncio.gather(*tasks, return_exceptions=True)
    tcp_srv.stop()
    spr_srv.stop()
    await asyncio.gather(t1, t2, return_exceptions=True)
    pygame.quit()
    print(f"saved {len(saved)} frames to {frames_dir}")
    if saved:
        _stitch(saved, RESULTS / "side_by_side_strip.png")


def _stitch(files, out):
    try:
        from PIL import Image
    except ImportError:
        print("Pillow not installed - skipping strip")
        return
    key_frames = [f for f in files if f.name.split("_")[-1][:5] not in {f"{0.5 * k:05.2f}" for k in range(1, 40)}]
    chosen = (key_frames or files)
    step = max(1, len(chosen) // 4)
    pick = [Image.open(f) for f in chosen[::step][:4]]
    w = pick[0].width
    h = sum(i.height for i in pick)
    strip = Image.new("RGB", (w, h), (30, 39, 46))
    y = 0
    for im in pick:
        strip.paste(im, (0, y))
        y += im.height
    strip.save(out)
    print(f"wrote {out}")


def main():
    ap = argparse.ArgumentParser(description="TCP vs SPRINT side-by-side demo")
    ap.add_argument("--port", type=int, default=5100)
    ap.add_argument("--delay", type=float, default=50.0, help="one-way delay ms")
    ap.add_argument("--jitter", type=float, default=5.0)
    ap.add_argument("--loss", type=float, default=5.0, help="loss percent")
    ap.add_argument("--seconds", type=float, default=6.0)
    ap.add_argument("--headless", action="store_true")
    a = ap.parse_args()
    try:
        asyncio.run(main_async(a))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
