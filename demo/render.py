"""
demo/render.py  --  Drawing helpers shared by the pygame client and the
side-by-side demo.  Nothing in here talks to the network; it only turns a
world (players + orbs) into pixels.

Remote players are drawn with *interpolation*: instead of showing the newest
snapshot (which would make other players teleport 30 times a second), we draw
the world as it was `INTERP_DELAY` seconds ago, sliding smoothly between the
two snapshots that surround that moment.  Our own player is drawn from the
client's prediction, so it responds to the keyboard instantly.
"""
from __future__ import annotations

import os
from typing import Deque, Dict, Optional, Tuple

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import pygame  # noqa: E402

from sprint.game import ARENA_H, ARENA_W, PLAYER_COLORS, PLAYER_RADIUS, World  # noqa: E402

NAVY = (0x2C, 0x3E, 0x50)
TEAL = (0x1A, 0xBC, 0x9C)
RED = (0xE7, 0x4C, 0x3C)
BG = (0x1E, 0x27, 0x2E)
GRID = (0x2A, 0x36, 0x42)
WHITE = (0xF4, 0xF6, 0xF7)
GREY = (0x95, 0xA5, 0xA6)
ORB = (0xF1, 0xC4, 0x0F)

INTERP_DELAY = 2 / 30.0     # draw remote players ~2 snapshots in the past (66 ms)
HUD_H = 70
SCALE = 0.7                 # arena units -> pixels

_fonts: Dict[int, "pygame.font.Font"] = {}


def font(size: int) -> "pygame.font.Font":
    if size not in _fonts:
        pygame.font.init()
        _fonts[size] = pygame.font.SysFont("dejavusans,notosans,arial", size, bold=(size >= 20))
    return _fonts[size]


def panel_size() -> Tuple[int, int]:
    return int(ARENA_W * SCALE), int(ARENA_H * SCALE) + HUD_H


# --------------------------------------------------------------- interpolation
def interpolated_players(snapshots: Deque[Tuple[float, int, World]], now: float,
                         delay: float = INTERP_DELAY) -> Dict[int, Tuple[float, float, int, bool]]:
    """Return {player_id: (x, y, score, dashing)} as of `now - delay`, sliding
    between the two snapshots that bracket that moment."""
    if not snapshots:
        return {}
    target = now - delay
    snaps = list(snapshots)
    before, after = None, None
    for s in snaps:
        if s[0] <= target:
            before = s
        else:
            after = s
            break
    if before is None:                     # everything is newer than target: use oldest
        before = snaps[0]
    if after is None:                      # nothing newer: hold the newest snapshot
        w = before[2]
        return {p.id: (p.x, p.y, p.score, p.dash_ticks > 0) for p in w.players.values()}
    t0, t1 = before[0], after[0]
    a = 0.0 if t1 <= t0 else max(0.0, min(1.0, (target - t0) / (t1 - t0)))
    out = {}
    for pid, p1 in after[2].players.items():
        p0 = before[2].players.get(pid, p1)
        out[pid] = (p0.x + (p1.x - p0.x) * a, p0.y + (p1.y - p0.y) * a, p1.score, p1.dash_ticks > 0)
    return out


# --------------------------------------------------------------------- drawing
def draw_panel(surface: "pygame.Surface", origin: Tuple[int, int], title: str,
               players: Dict[int, Tuple[float, float, int, bool]], names: Dict[int, str],
               orbs, my_id: Optional[int], me_pos: Optional[Tuple[float, float]],
               ghost_pos: Optional[Tuple[float, float]], hud_lines, accent=TEAL) -> None:
    """Draw one arena panel.  `me_pos` is where the local player is drawn
    (predicted position for SPRINT); `ghost_pos` is where the server last said
    it was (drawn hollow) so the difference between the two is visible."""
    ox, oy = origin
    w, h = panel_size()
    pygame.draw.rect(surface, BG, (ox, oy, w, h))
    # title bar
    pygame.draw.rect(surface, NAVY, (ox, oy, w, HUD_H))
    surface.blit(font(22).render(title, True, accent), (ox + 12, oy + 8))
    for i, line in enumerate(hud_lines[:2]):
        surface.blit(font(14).render(line, True, WHITE), (ox + 12, oy + 38 + i * 16))
    # arena
    ay = oy + HUD_H
    for gx in range(0, ARENA_W + 1, 100):
        x = ox + int(gx * SCALE)
        pygame.draw.line(surface, GRID, (x, ay), (x, ay + int(ARENA_H * SCALE)))
    for gy in range(0, ARENA_H + 1, 100):
        y = ay + int(gy * SCALE)
        pygame.draw.line(surface, GRID, (ox, y), (ox + w, y))
    pygame.draw.rect(surface, GREY, (ox, ay, w, int(ARENA_H * SCALE)), 2)

    def P(x, y):
        return ox + int(x * SCALE), ay + int(y * SCALE)

    for o in orbs:
        cx, cy = P(o.x, o.y)
        pygame.draw.circle(surface, ORB, (cx, cy), 9)
        pygame.draw.circle(surface, WHITE, (cx, cy), 9, 1)
    r = int(PLAYER_RADIUS * SCALE)
    for pid, (x, y, score, dashing) in players.items():
        if pid == my_id:
            continue
        col = PLAYER_COLORS[(pid - 1) % len(PLAYER_COLORS)]
        cx, cy = P(x, y)
        pygame.draw.circle(surface, col, (cx, cy), r + (3 if dashing else 0))
        pygame.draw.circle(surface, WHITE, (cx, cy), r + (3 if dashing else 0), 2)
        surface.blit(font(13).render(f"{names.get(pid, pid)} {score}", True, WHITE), (cx - 18, cy - r - 16))
    if my_id is not None:
        col = PLAYER_COLORS[(my_id - 1) % len(PLAYER_COLORS)]
        if ghost_pos is not None:
            gx, gy = P(*ghost_pos)
            pygame.draw.circle(surface, GREY, (gx, gy), r, 2)
            surface.blit(font(11).render("server", True, GREY), (gx - 16, gy + r + 4))
        if me_pos is not None:
            cx, cy = P(*me_pos)
            info = players.get(my_id)
            dashing = info[3] if info else False
            pygame.draw.circle(surface, col, (cx, cy), r + (3 if dashing else 0))
            pygame.draw.circle(surface, WHITE, (cx, cy), r + (3 if dashing else 0), 3)
            label = f"{names.get(my_id, 'me')} {info[2] if info else 0}"
            surface.blit(font(13).render(label, True, WHITE), (cx - 18, cy - r - 16))


def draw_events(surface: "pygame.Surface", origin: Tuple[int, int], events, colour=GREY) -> None:
    ox, oy = origin
    for i, e in enumerate(list(events)[-5:]):
        surface.blit(font(13).render(e, True, colour), (ox, oy + i * 15))
