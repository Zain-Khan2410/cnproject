#!/usr/bin/env python3
"""
qdisc_sampler.py - bottleneck queue sampler. Runs INSIDE router R1.

Every --interval seconds it reads `tc -s qdisc show dev r1-eth1` and records
the tbf queue backlog (bytes and packets) and the cumulative drop counter.

backlog_bytes * 8 / link_rate is the exact queueing delay a packet arriving
at that moment would wait, so this gives a second, direct measurement of
queueing delay next to the RTT-based one from ss.
"""
import argparse
import csv
import os
import signal
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parsers import parse_tc_tbf  # noqa: E402

_stop = False


def _handle_stop(signum, frame):
    global _stop
    _stop = True


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dev", required=True)
    ap.add_argument("--interval", type=float, default=0.05)
    ap.add_argument("--duration", type=float, default=70.0)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    cmd = ["tc", "-s", "qdisc", "show", "dev", a.dev]
    with open(a.out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t_epoch", "backlog_bytes", "backlog_pkts", "dropped",
                    "sent_bytes", "sent_pkts"])
        t_end = time.time() + a.duration
        next_t = time.time()
        while not _stop and time.time() < t_end:
            now = time.time()
            text = subprocess.run(cmd, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL,
                                  universal_newlines=True).stdout
            q = parse_tc_tbf(text)
            if q:
                w.writerow(["%.4f" % now, q["backlog_bytes"], q["backlog_pkts"],
                            q["dropped"], q["sent_bytes"], q["sent_pkts"]])
                f.flush()
            next_t += a.interval
            delay = next_t - time.time()
            if delay > 0:
                time.sleep(delay)
            else:
                next_t = time.time()


if __name__ == "__main__":
    main()
