"""
tests/test_protocol.py  --  unit tests for the SPRINT wire format and mechanisms.

    python3 -m unittest -v tests.test_protocol        (or: pytest -q)
"""
import random
import unittest

from sprint.client import K_MAX, K_MIN, choose_redundancy
from sprint.game import BTN_DASH, BTN_RIGHT, BTN_UP, Player, World
from sprint.netem import NetEm
from sprint.packet import HEADER_SIZE, Header, PacketType, seq_diff, seq_gt
from sprint.reliability import Channel, decode_reliable_block, encode_reliable_block
from sprint.snapshot import decode_inputs, decode_snapshot, encode_inputs, encode_snapshot


class HeaderTests(unittest.TestCase):
    def test_roundtrip_and_size(self):
        h = Header(PacketType.SNAPSHOT, seq=65535, ack=12, ack_bits=0xDEADBEEF, tick=4242)
        raw = h.pack()
        self.assertEqual(len(raw), HEADER_SIZE)
        self.assertEqual(raw[0], 0x53)
        self.assertEqual(Header.unpack(raw), h)

    def test_foreign_packet_rejected(self):
        with self.assertRaises(ValueError):
            Header.unpack(b"\x00" * 12)
        with self.assertRaises(ValueError):
            Header.unpack(b"S\x13\x00")

    def test_serial_arithmetic_wraps(self):
        self.assertTrue(seq_gt(1, 65535))
        self.assertFalse(seq_gt(65535, 1))
        self.assertEqual(seq_diff(2, 65534), 4)


class ChannelTests(unittest.TestCase):
    def _exchange(self, drop, n=70):
        """a sends n packets, b answers every one it receives (continuous feedback)."""
        a, b = Channel(), Channel()
        for t in range(n):
            h = a.make_header(PacketType.INPUT, t)
            if t in drop:
                continue
            b.on_receive(h)
            a.on_receive(b.make_header(PacketType.SNAPSHOT, t))
        return a, b

    def test_ack_bitfield_reports_exact_losses(self):
        a, _ = self._exchange(drop={20, 21, 22, 30})
        self.assertEqual(a.packets_lost, 4)                   # detected once they left the 33-packet window
        self.assertEqual(a.longest_loss_run, 3)               # 20,21,22 is a burst of three
        self.assertAlmostEqual(a.loss_est, 4 / 70, delta=0.01)
        self.assertGreater(a.rtt_ms, 0.0)

    def test_duplicates_and_stale_ignored(self):
        a, b = Channel(), Channel()
        h = a.make_header(PacketType.INPUT, 0)
        self.assertIsNotNone(b.on_receive(h))
        self.assertIsNone(b.on_receive(h))
        self.assertEqual(b.duplicates, 1)

    def test_reliable_messages_ordered_and_once(self):
        a, b = Channel(), Channel()
        a.queue_reliable(b"one")
        a.queue_reliable(b"two")
        h = a.make_header(PacketType.PING, 0)
        items = a.attach_reliable(h)
        raw = encode_reliable_block(items)
        got, _ = decode_reliable_block(raw, 0)
        self.assertEqual(b.accept_reliable(got[::-1]), [b"one", b"two"])   # out of order in, in order out
        self.assertEqual(b.accept_reliable(got), [])                       # duplicates dropped
        b.on_receive(h)
        a.on_receive(b.make_header(PacketType.PING, 0))
        self.assertEqual(len(a.pending), 0)                                # acked -> no longer pending


class RedundancyRuleTests(unittest.TestCase):
    def test_rate_rule_table(self):
        expect = {0.0: 2, 0.01: 2, 0.02: 3, 0.05: 4, 0.10: 4, 0.20: 6, 0.30: 8, 0.50: 12}
        for p, k in expect.items():
            self.assertEqual(choose_redundancy(p, samples=100), k, p)

    def test_residual_loss_below_target(self):
        for p in (0.02, 0.05, 0.1, 0.2, 0.3, 0.4):
            k = choose_redundancy(p, samples=100)
            self.assertLessEqual(p ** k, 1e-4 * (1 + 1e-9))

    def test_burst_rule_and_clamps(self):
        self.assertEqual(choose_redundancy(0.05, 100, longest_run=3), 4)          # floor: longest burst + 1
        self.assertEqual(choose_redundancy(0.05, 100, longest_run=5), 6)
        self.assertEqual(choose_redundancy(0.05, 100, longest_run=3, mean_run=3.0), 12)   # geometric bursts, L = 3
        self.assertEqual(choose_redundancy(0.05, 100, longest_run=2, mean_run=1.5), 5)    # L = 1.5 -> (1/3)^K <= 1e-2
        self.assertEqual(choose_redundancy(0.20, 100, longest_run=2, mean_run=1.25), 6)   # random 20 %: rate rule wins
        self.assertEqual(choose_redundancy(0.0, 100, longest_run=40), 12)    # capped at the hard ceiling
        self.assertEqual(choose_redundancy(0.0, 3), 4)                        # K_START before 50 samples
        self.assertGreaterEqual(choose_redundancy(0.0, 100), K_MIN)
        self.assertLessEqual(choose_redundancy(0.99, 100), K_MAX)


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.w.rng.seed(1)
        self.w.spawn_orbs()
        self.w.add_player(1, "a")
        self.w.add_player(2, "b")
        for _ in range(10):
            self.w.step()
        self.base = self.w.freeze()
        self.base_tick = self.w.tick
        World.apply_input(self.w.players[1], BTN_RIGHT)
        self.w.step()

    def test_full_snapshot_roundtrip(self):
        raw = encode_snapshot(self.w, None, 0xFFFF, 7)
        world, lp, base, _ = decode_snapshot(raw, 0, self.w.tick, {})
        self.assertEqual(lp, 7)
        self.assertEqual(base, 0xFFFF)
        self.assertEqual({p.id: (p.x, p.y) for p in world.players.values()},
                         {p.id: (p.x, p.y) for p in self.w.players.values()})

    def test_delta_is_small_and_needs_its_baseline(self):
        full = encode_snapshot(self.w, None, 0xFFFF, 7)
        delta = encode_snapshot(self.w, self.base, self.base_tick, 7)
        self.assertLess(len(delta), len(full) / 2)
        world, _, _, _ = decode_snapshot(delta, 0, self.w.tick, {self.base_tick: self.base})
        self.assertEqual(world.players[1].x, self.w.players[1].x)
        missing, _, _, _ = decode_snapshot(delta, 0, self.w.tick, {})
        self.assertIsNone(missing)                                          # cannot decode without baseline

    def test_input_block_roundtrip(self):
        raw = encode_inputs(65534, [BTN_UP, BTN_UP | BTN_DASH, 0])
        first, buttons, off = decode_inputs(raw, 0)
        self.assertEqual((first, buttons, off), (65534, [BTN_UP, BTN_UP | BTN_DASH, 0], len(raw)))


class DeterminismTests(unittest.TestCase):
    def test_same_inputs_same_state(self):
        def run(seed):
            w = World(); w.rng.seed(seed); w.spawn_orbs(); w.add_player(1, "p")
            rng = random.Random(3)
            for _ in range(300):
                World.apply_input(w.players[1], rng.choice([0, BTN_UP, BTN_RIGHT, BTN_RIGHT | BTN_DASH]))
                w.step()
            p = w.players[1]
            return (p.x, p.y, p.score, sorted((o.id, o.x, o.y) for o in w.orbs.values()))
        self.assertEqual(run(5), run(5))

    def test_player_stays_in_arena(self):
        p = Player(1, "p", x=0, y=0)
        for _ in range(50):
            World.apply_input(p, 4 | 1)    # LEFT | UP into the corner
        self.assertGreaterEqual(p.x, 0)
        self.assertGreaterEqual(p.y, 0)


class NetEmTests(unittest.TestCase):
    def test_loss_rate_is_honoured(self):
        ne = NetEm(0, 0, 0.10, seed=1)
        dropped = sum(1 for _ in range(20000) if ne.should_drop())
        self.assertAlmostEqual(dropped / 20000, 0.10, delta=0.01)

    def test_bursty_loss_makes_runs(self):
        ne = NetEm(0, 0, 0.10, seed=1, burst_len=4)
        runs, cur = [], 0
        for _ in range(20000):
            if ne.should_drop():
                cur += 1
            elif cur:
                runs.append(cur); cur = 0
        self.assertGreater(sum(runs) / len(runs), 2.0)


if __name__ == "__main__":
    unittest.main()
