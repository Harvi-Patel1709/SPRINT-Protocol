# SPRINT — a game network protocol that reduces latency

**S**elective-reliability, **P**rediction-enabled, **R**edundant-**I**nput **N**etwork **T**ransport

BCSE308P Computer Networks Lab · Review-1 · Harvi Bhavin Patel (24BCE2557) · SCOPE, VIT Vellore
Faculty: Sudarshan Nandy · Slot L7+L8 · SJT622

> **Topic:** *Design a protocol for the game which reduces the latency.*

SPRINT is a complete application-layer protocol over UDP, implemented from scratch in Python
(standard library only), together with a small multiplayer game ("Orb Rush") that uses it, a
naive TCP + JSON implementation of the *same* game as the baseline, a user-space network
emulator, an automated benchmark suite, and a Wireshark dissector.

## Why it reduces latency — the five ideas

| # | Idea | Effect on latency |
|---|---|---|
| 1 | **UDP + 12-byte binary header with piggybacked ACKs** (ack + 32-bit bitfield in every packet) | No head-of-line blocking, no ACK packets, no handshake, tiny packets. |
| 2 | **Loss-adaptive, burst-aware redundant inputs** — every INPUT packet repeats the last *K* inputs; *K* is chosen from the *measured* loss rate (*p*^K ≤ 10⁻⁴) and from the measured burst length (P(burst outlasts K) ≤ 10⁻²) | A lost packet is repaired by the **next** packet (~16 ms), not by a retransmission round trip. 0 % inputs lost at 20 % random loss; 10× fewer lost under bursty loss than the rate rule alone. |
| 3 | **Delta snapshots against the last client-acknowledged baseline** | State updates are ~36 bytes instead of ~250; 4.3× less bandwidth; a lost snapshot never makes the next one undecodable. |
| 4 | **Selective reliability** — only events (joins, leaves, orb pick-ups) are retransmitted; positions never are | Fresh state is never delayed behind stale state. |
| 5 | **Client-side prediction + server reconciliation** | The player's own character moves the same frame the key is pressed: 0 ms felt latency instead of one round trip. |

Ideas 2 and 3 together are the novelty: the redundancy level and the delta baseline are both
driven by the acknowledgement information that already rides for free in every header.

## Results (emulated network, RTT 80 ms, 60 inputs/s, 30 snapshots/s, 2 players)

| network loss | metric | TCP + JSON baseline | **SPRINT** |
|---|---|---|---|
| 0 % | input delivery, worst-case (p99) | 48.6 ms | 48.3 ms (fair: same network) |
| 5 % | input delivery, mean / p99 | 63.0 / 172.5 ms | **41.4 / 59.8 ms** |
| 20 % | input delivery, mean / p99 | 116.8 / 176.6 ms | **45.5 / 78.5 ms** |
| 5 % | inputs lost for good | 0 % (TCP retransmits) | **0 %** (4.1 % without redundancy) |
| 5 % bursty | inputs lost for good / input p99 | 0 % / 172.9 ms | **0.24 % / 129.4 ms** (rate rule alone: 2.44 % / 80.1 ms) |
| 20 % | inputs lost for good | 0 % | **0 %** (22 % without redundancy) |
| 0 → 20 % | key press → own player moves on screen (mean) | 99 → 303 ms | **0 ms** (prediction) |
| any | world-state freshness, p99 | 219–227 ms | **~48 ms** |
| any | bandwidth server→client per player | 69 kbps | **16 kbps** |
| any | average server→client packet payload | 248 bytes | **36 bytes** |

* At 250 ms RTT (Experiment B) the baseline's felt lag reaches 412 ms; SPRINT's stays 0 ms and its worst-case input delivery is 143 ms vs 425 ms.
* Under *bursty* loss (Experiment D, 5 % in bursts of ~3, 18 s runs) the rate rule alone loses 2.44 % of inputs; the burst rule cuts that to 0.24 % (10× fewer) while staying 25 % faster than TCP at the worst case (p99 129 vs 173 ms) with 4.6× fresher world state (48 vs 224 ms). Inputs that survive a long burst arrive late, so p99 rises from 80 ms (rate rule) to 129 ms: a lost input traded for a late one.
* Experiment C shows K rising from 2 to 6 within ~2 s of the loss jumping to 15 %, and falling back when the network recovers.
* Experiment E (scalability, 2 → 16 players): server→client bandwidth per player grows 69 → 279 kbit/s for TCP + JSON but only 16 → 40 kbit/s for SPRINT (7× slower growth); JSON packets reach 1 122 bytes while SPRINT deltas stay at 131 bytes; latency unchanged (p99 58 ms).

All figures are in `results/`. The TCP loss model is *optimistic* for TCP (fast-retransmit stall only, no RTO back-off / congestion control), so the real gap is larger.

## Repository layout

```
sprint/            the protocol
  packet.py        12-byte header, packet types, hexdump
  reliability.py   Channel: piggybacked acks, RTT (RFC 6298), loss estimate, reliable messages
  snapshot.py      delta snapshot + redundant input encoding
  game.py          "Orb Rush" deterministic game rules (shared by client & server)
  server.py        authoritative UDP server (60 Hz ticks, 30 Hz delta snapshots)
  client.py        headless client: prediction, reconciliation, adaptive K
  netem.py         user-space network emulator (delay, jitter, random/bursty loss)
  metrics.py       latency / loss / bandwidth measurement
baseline/          the same game over TCP + JSON, no prediction, full state (comparison)
testbed/           benchmark.py (experiments A–E) and plot_results.py (fig1–fig8)
tests/             16 unit tests: header, serial arithmetic, acks & loss/burst detection, reliable
                   ordering, redundancy rule, delta snapshots, determinism, emulator
demo/              run_live.py (console), gui_client.py (pygame), side_by_side.py (TCP vs SPRINT)
tools/             decode.py (packet anatomy), sprint_dissector.lua (Wireshark), linux_netem.sh
docs/              PROTOCOL_SPEC.md — the formal specification; site/ — generator of the interactive showcase page
results/           benchmark.csv, figures, live_trace.txt, demo frames
```

## How to run

```bash
pip install -r requirements.txt          # matplotlib / pygame / pillow are optional extras

# 1. one-command live demo (server + 2 bots over a bad emulated network, packet anatomy, stats)
python3 -m demo.run_live --loss 8 --delay 50

# 2. play it yourself
python3 -m sprint.server --loss 5 --delay 40           # terminal 1
python3 -m demo.gui_client --name Harvi --loss 5 --delay 40   # terminal 2 (arrows/WASD, SPACE = dash)
python3 -m sprint.client --name Bot --loss 5 --delay 40       # terminal 3 (a bot opponent)

# 3. TCP vs SPRINT with identical keys and network, side by side
python3 -m demo.side_by_side --loss 5 --delay 50       # add --headless to only save frames

# 4. reproduce every number and graph in this README (~4 minutes)
python3 -m testbed.benchmark --duration 6 --reset
python3 -m testbed.plot_results

# 5. explain any packet byte by byte
python3 -m tools.decode 5312000100000000000000010100000000

# 6. run the unit tests
python3 -m unittest -v tests.test_protocol
```

`--delay` is the one-way delay applied to the packets that side sends, so running server and
client with `--delay 40` gives an 80 ms round trip. On Linux, `sudo tools/linux_netem.sh on 40 5 5`
applies the same impairment with the kernel's `tc netem` instead of the emulator, and
`tools/sprint_dissector.lua` lets Wireshark decode every SPRINT field.

## Honest limitations
* The TCP baseline's loss behaviour is emulated in user space (fast-retransmit stall, optimistic for TCP).
* Very long loss bursts (longer than 12 packets, i.e. > 200 ms outages) still lose inputs: 0.24 % at 5 % bursty loss.
* No encryption / anti-spoofing; the protocol targets LAN and lab networks.
