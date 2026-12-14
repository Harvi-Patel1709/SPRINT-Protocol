# SPRINT Protocol Specification (v1)

**SPRINT** — *Selective-reliability, Prediction-enabled, Redundant-Input Network Transport*
An application-layer protocol over UDP for real-time multiplayer games.

Author: Harvi Bhavin Patel (24BCE2557) · BCSE308P Computer Networks Lab · VIT Vellore

---

## 1. Design goals

| Goal | How SPRINT meets it |
|---|---|
| Lowest possible input-to-action latency | Client-side prediction: the local player moves the same frame the key is pressed; the server only *confirms*. |
| No head-of-line blocking | UDP datagrams. A lost packet never delays the packets behind it. |
| Zero-RTT loss recovery for inputs | Every INPUT packet repeats the last **K** inputs. A lost packet is repaired by the *next* packet (≈16 ms later), not by a retransmission round trip. |
| Adapt to the network instead of assuming it | **K** is chosen from the measured loss rate so that the probability an input is lost for good stays below 10⁻⁴. |
| Small packets | 12-byte binary header, delta-compressed snapshots, integer coordinates. |
| Reliability only where it is needed | Score / join / leave events are delivered reliably and in order; positions are not retransmitted (fresh state beats stale state). |
| No dedicated ACK traffic | Acknowledgements are piggybacked in every header (ACK + 32-bit bitfield). |

## 2. Transport

* UDP, default server port **5000**, any client port.
* All multi-byte fields are **big-endian** (network byte order).
* Maximum datagram size used: < 600 bytes (well under the 1280-byte IPv6 minimum MTU; no fragmentation).
* A session is identified by the client's `(IP, port)` pair; no cookies are needed on a LAN/lab network.

## 3. Common header (12 bytes)

```
 0                   1                   2                   3
 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1
+---------------+-------+-------+-------------------------------+
|  MAGIC 'S'    |  VER  | TYPE  |        SEQUENCE (16 bit)      |
+---------------+-------+-------+-------------------------------+
|         ACK (16 bit)          |     ACK BITFIELD (32 bit)     |
+-------------------------------+                               |
|     (ack bitfield cont.)      |         TICK (16 bit)         |
+-------------------------------+-------------------------------+
```

| Field | Size | Meaning |
|---|---|---|
| MAGIC | 1 | `0x53` (`'S'`). Any other value → packet silently dropped. |
| VER / TYPE | 1 | High nibble = protocol version (1). Low nibble = packet type (§4). |
| SEQUENCE | 2 | Sender's own packet counter, wraps modulo 65536. |
| ACK | 2 | Highest SEQUENCE the sender has received from its peer. |
| ACK BITFIELD | 4 | Bit *i* set ⇒ packet `ACK − 1 − i` was also received. |
| TICK | 2 | Sender's game tick (server tick in SNAPSHOT, client tick in INPUT). |

Sequence comparison uses serial-number arithmetic (RFC 1982 style): `a > b` iff `(a − b) mod 65536 < 32768`.

## 4. Packet types

| Type | Value | Direction | Body |
|---|---|---|---|
| CONNECT | 0 | C → S | `name_len(1) name(name_len)` |
| ACCEPT | 1 | S → C | `player_id(1) tick_rate(1) snapshot_every(1) arena_w(2) arena_h(2)` |
| INPUT | 2 | C → S | `K(1) first_seq(2) buttons(1)×K` + reliable block |
| SNAPSHOT | 3 | S → C | delta world state (§6) + reliable block |
| PING | 4 | both | reliable block only (keep-alive / ack carrier) |
| DISCONNECT | 5 | both | none |
| EVENT | 6 | both | reliable block only |

## 5. Redundant input block (INPUT)

```
K(1)  first_seq(2)  buttons[0] … buttons[K-1]     (1 byte each)
```
`buttons` bits: `1=UP 2=DOWN 4=LEFT 8=RIGHT 16=DASH`.
Input *i* in the block has sequence `first_seq + i`. The server applies every input whose sequence is greater than the last one it processed, in order, and ignores the rest (duplicates cost nothing).

### 5.1 Loss-adaptive, burst-aware redundancy rule
Let *p* be the measured uplink loss rate (fraction of the last 100 packets that were never acknowledged), *R* the longest run of consecutively lost packets and *L* the mean run length among the last 40 loss events (all three read from the peer's ack bitfields). The client sends

```
K_rate  = ceil( ln(1e-4) / ln(p) )                    random loss:  p^K ≤ 1e-4
K_burst = max( R + 1, ceil( ln(1e-2) / ln((L-1)/L) ) ) bursty loss:  P(burst outlasts K) ≤ 1e-2
                                                       (K_burst = 0 when L ≤ 1.05, i.e. isolated losses)
K       = clamp( max(K_rate, K_burst), 2, 12 )         (K = 4 until 50 packets have been measured)
```

| measured loss (isolated) | 0–1 % | 2 % | 5 % | 10 % | 20 % | 30 % | ≥ 46 % |
|---|---|---|---|---|---|---|---|
| K_rate | 2 | 3 | 4 | 4 | 6 | 8 | 12 |

| mean burst length L | 1.0 | 1.25 | 1.5 | 2 | 3 |
|---|---|---|---|---|---|
| K_burst | 0 | 3 | 5 | 7 | 12 |

The rate rule keeps fewer than one input in ten thousand from being lost on a random-loss link; the burst rule models bursts as geometric (a Gilbert–Elliott channel) and keeps fewer than one burst in a hundred from outlasting the copies. The cost is `K − 1` extra bytes per packet, spent only when the measurements call for them.

## 6. Delta snapshot (SNAPSHOT)

```
last_processed_input(2)   highest input seq of THIS client applied by the server
baseline_tick(2)          tick of the snapshot this delta is relative to; 0xFFFF = FULL
n_players(1) { id(1) mask(1) [x(2)] [y(2)] [score(2)] [flags(1)] }   changed players / fields only
n_removed(1) { id(1) }
n_orbs(1)    { id(1) x(2) y(2) }                                       moved orbs only
reliable block (§7)
```
`mask` bits: `1=x 2=y 4=score 8=flags`. `flags` bit 0 = dashing.

**Baseline rule.** The server keeps the last 256 ticks of world history. For each client it uses as baseline the newest snapshot that client has **acknowledged** (learned from the ACK bitfield). A client acknowledges a snapshot **only after it decoded it successfully**, so the server can never reference a state the client does not own. If no acked baseline exists (start-up, or a burst of losses), a FULL snapshot is sent.

## 7. Reliable block

```
count(1)  { msg_id(2) len(1) data(len) } × count
```
Reliable messages get a 16-bit id, are attached to every outgoing packet (max 16 per packet) until a header acknowledges a packet that carried them, and are delivered to the application in id order exactly once. Event payloads:

| Event | data |
|---|---|
| PLAYER_JOINED (1) | `id(1) name(…)` |
| PLAYER_LEFT (2) | `id(1)` |
| ORB_COLLECTED (3) | `player_id(1) orb_id(1) new_score(2)` |
| CHAT (4) | `id(1) text(…)` |

## 8. Acknowledgement, RTT and loss measurement

* Each peer records the send time of its last 256 packets.
* On every received header, the sequences named by `ACK` and the bitfield are marked acknowledged; the newest of them gives an RTT sample smoothed as in RFC 6298 (`SRTT`, `RTTVAR`).
* A sent packet older than `ACK − 32` that was never acknowledged is counted as **lost**. The loss estimate is the lost fraction of the last 100 resolved packets and drives §5.1.

## 9. Client behaviour (per tick, 60 Hz)

1. Read the buttons.
2. **Predict**: apply them to the local player immediately (same deterministic integer code as the server).
3. Send INPUT with the last K inputs.
4. On SNAPSHOT: decode the delta, ack it, then **reconcile** — restart the local player from the server's authoritative position at `last_processed_input` and replay every input sent after it. If prediction was correct the result is identical and nothing visibly changes.
5. Draw other players by **interpolating** between the two snapshots that surround `now − 66 ms`.

## 10. Server behaviour (per tick, 60 Hz)

1. Apply, in order, every unseen input from each client's latest INPUT block.
2. Advance the world (orb pick-ups become reliable ORB_COLLECTED events).
3. Store the world in the 256-tick history.
4. Every 2nd tick, send each client a delta SNAPSHOT against its acked baseline, carrying any unacknowledged reliable events.
5. Drop clients silent for more than 5 s.

## 11. Connection state machine

```
   CLIENT                                   SERVER
   ------                                   ------
   CONNECTING --CONNECT (every 250 ms)-->    (assign id, queue PLAYER_JOINED to all)
              <--ACCEPT---------------------
   PLAYING    --INPUT 60/s----------------->  applies inputs
              <--SNAPSHOT 30/s--------------  delta vs acked baseline
   LEAVING    --DISCONNECT----------------->  PLAYER_LEFT to all
              (or 5 s silence -> timeout)
```

## 12. Security & robustness notes

* Foreign or malformed datagrams are rejected by the magic byte and length checks.
* A duplicate or stale (> 64 behind) packet is ignored.
* Sequence numbers, ids and ticks all wrap safely (serial arithmetic).
* Not covered (future work): encryption, connection cookies against spoofed CONNECT floods, NAT keep-alive tuning.

## 13. Network emulation used in the evaluation

`sprint/netem.py` delays, jitters, drops and (optionally) burst-drops packets in user space so the experiments run on any OS. For TCP it emulates the observable cost of a loss — a fast-retransmit stall of about one RTT plus three segment intervals — which is *optimistic* for TCP; real kernels also apply RTO back-off and congestion control. `tools/linux_netem.sh` applies the same impairments with the Linux kernel's `tc netem` for a real-kernel run.
