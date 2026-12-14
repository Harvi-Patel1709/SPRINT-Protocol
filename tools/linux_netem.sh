#!/usr/bin/env bash
# tools/linux_netem.sh -- apply REAL kernel network impairment with tc netem
# (Linux only, needs root).  Use it to repeat the experiments without the
# user-space emulator, e.g. on the lab machines:
#
#   sudo tools/linux_netem.sh on  40 5 5      # 40 ms delay, +/-5 ms jitter, 5 % loss on loopback
#   python3 -m sprint.server & python3 -m demo.gui_client --name Harvi
#   sudo tools/linux_netem.sh off
#
# Loopback is impaired in BOTH directions, so RTT = 2 x delay, like the emulator.
set -e
IFACE=${IFACE:-lo}
case "${1:-}" in
  on)
    DELAY=${2:-40}; JITTER=${3:-5}; LOSS=${4:-0}
    tc qdisc del dev "$IFACE" root 2>/dev/null || true
    tc qdisc add dev "$IFACE" root netem delay "${DELAY}ms" "${JITTER}ms" distribution normal loss "${LOSS}%"
    echo "netem ON  ($IFACE): delay ${DELAY}ms +/-${JITTER}ms, loss ${LOSS}%"
    tc qdisc show dev "$IFACE";;
  off)
    tc qdisc del dev "$IFACE" root 2>/dev/null || true
    echo "netem OFF ($IFACE)";;
  *)
    echo "usage: $0 on <delay_ms> <jitter_ms> <loss_percent> | off"; exit 1;;
esac
