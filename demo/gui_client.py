"""
demo/gui_client.py  --  The playable SPRINT client (pygame).

    python -m demo.gui_client --name Harvi [--host 127.0.0.1 --port 5000]
                              [--delay 50 --jitter 5 --loss 8]      # emulate a bad network
                              [--headless --seconds 6]              # save PNG frames instead of opening a window

Controls: arrow keys / WASD to move, SPACE to dash, ESC to quit.

It is a thin wrapper around sprint.client.SprintClient: the network code is
identical to the headless bot; this file only adds keyboard input and drawing.
The HUD shows the live protocol statistics that make the project's ideas
visible: RTT, jitter, measured loss, the current redundancy K and the size of
the last reconciliation correction.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import time
from pathlib import Path

from sprint.client import SprintClient
from sprint.game import BTN_DASH, BTN_DOWN, BTN_LEFT, BTN_RIGHT, BTN_UP
from sprint.netem import NetEm


def keyboard_buttons(pygame) -> int:
    keys = pygame.key.get_pressed()
    b = 0
    if keys[pygame.K_UP] or keys[pygame.K_w]:
        b |= BTN_UP
    if keys[pygame.K_DOWN] or keys[pygame.K_s]:
        b |= BTN_DOWN
    if keys[pygame.K_LEFT] or keys[pygame.K_a]:
        b |= BTN_LEFT
    if keys[pygame.K_RIGHT] or keys[pygame.K_d]:
        b |= BTN_RIGHT
    if keys[pygame.K_SPACE]:
        b |= BTN_DASH
    return b


async def render_loop(client: SprintClient, screen, pygame, headless: bool, seconds: float,
                      frames_dir: Path, render):
    clock_t = time.perf_counter()
    t_end = clock_t + seconds if seconds else None
    frame = 0
    while client.running and (t_end is None or time.perf_counter() < t_end):
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT or (ev.type == pygame.KEYDOWN and ev.key == pygame.K_ESCAPE):
                client.stop()
        now = time.perf_counter()
        players = render.interpolated_players(client.snapshots, now)
        me = client.me
        me_pos = (me.x, me.y) if me is not None else None
        srv_me = client.world.players.get(client.my_id) if (client.world and client.my_id is not None) else None
        ghost = (srv_me.x, srv_me.y) if srv_me is not None else None
        ch = client.channel
        hud = [f"RTT {ch.rtt_ms:5.1f} ms   jitter {ch.jitter_ms:4.1f} ms   uplink loss {ch.loss_est * 100:4.1f}%   "
               f"K = {client.K} inputs/packet",
               f"snapshots {client.snapshots_received}   undecodable {client.undecodable}   "
               f"last correction {client.last_correction:.1f} units   score {me.score if me else 0}"]
        screen.fill(render.BG)
        draw_players = dict(players)
        if me is not None:
            draw_players[client.my_id] = (me.x, me.y, me.score, me.dash_ticks > 0)
        render.draw_panel(screen, (0, 0), f"SPRINT  -  {client.name}", draw_players, client.names,
                          client.world.orbs.values() if client.world else [], client.my_id, me_pos, ghost, hud)
        render.draw_events(screen, (8, render.panel_size()[1] + 6), client.events)
        pygame.display.flip()
        frame += 1
        if headless and frame % 30 == 0:
            frames_dir.mkdir(parents=True, exist_ok=True)
            pygame.image.save(screen, str(frames_dir / f"gui_{frame // 30:03d}.png"))
        await asyncio.sleep(1 / 60)
    client.stop()


def main():
    ap = argparse.ArgumentParser(description="SPRINT pygame client")
    ap.add_argument("--name", default="Harvi")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5000)
    ap.add_argument("--delay", type=float, default=0.0, help="emulated one-way delay ms for packets this side sends")
    ap.add_argument("--jitter", type=float, default=0.0)
    ap.add_argument("--loss", type=float, default=0.0, help="emulated loss percent")
    ap.add_argument("--headless", action="store_true", help="no window; save frames to results/frames/")
    ap.add_argument("--seconds", type=float, default=0.0, help="run time (0 = until ESC)")
    ap.add_argument("--bot", action="store_true", help="let the bot AI play instead of the keyboard")
    a = ap.parse_args()

    if a.headless:
        os.environ["SDL_VIDEODRIVER"] = "dummy"
        os.environ["SDL_AUDIODRIVER"] = "dummy"
    import pygame
    from demo import render
    pygame.init()
    w, h = render.panel_size()
    screen = pygame.display.set_mode((w, h + 90))
    pygame.display.set_caption("SPRINT - Orb Rush")

    netem = NetEm(a.delay, a.jitter, a.loss / 100.0) if (a.delay or a.jitter or a.loss) else None
    src = None if a.bot else (lambda c: keyboard_buttons(pygame))
    client = SprintClient(a.name, netem=netem, input_source=src, log=print, trace_packets=0)
    frames_dir = Path(__file__).resolve().parent.parent / "results" / "frames"

    async def _main():
        net_task = asyncio.create_task(client.run(a.host, a.port, a.seconds or None))
        await asyncio.sleep(0.05)
        await render_loop(client, screen, pygame, a.headless, a.seconds, frames_dir, render)
        await net_task

    try:
        asyncio.run(_main())
    except KeyboardInterrupt:
        pass
    finally:
        pygame.quit()


if __name__ == "__main__":
    main()
