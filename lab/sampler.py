#!/usr/bin/env python3
"""
sampler.py - cwnd / RTT sampler. Runs INSIDE a sender host (h1 or h2).

Every --interval seconds (50 ms by default) it runs

    ss -tin state established dst <receiver> dport = :<port>

and appends one CSV row per matching TCP socket:
time, local port, algorithm, cwnd, ssthresh, smoothed RTT, min RTT,
bytes acked, total retransmissions, unacked packets, delivery and pacing rate.

Both the iperf3 control connection and the data connection match the filter;
the analysis later keeps only the data socket (the one with most bytes acked).
"""
import argparse
import csv
import os
import signal
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parsers import SS_CSV_COLUMNS, parse_ss_output  # noqa: E402

_stop = False


def _handle_stop(signum, frame):
    global _stop
    _stop = True


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dst", required=True, help="receiver IP")
    ap.add_argument("--dport", required=True, type=int, help="receiver port")
    ap.add_argument("--interval", type=float, default=0.05)
    ap.add_argument("--duration", type=float, default=70.0)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    cmd = ["ss", "-tin", "state", "established",
           "dst", a.dst, "dport", "=", ":%d" % a.dport]

    with open(a.out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(SS_CSV_COLUMNS)
        t_end = time.time() + a.duration
        next_t = time.time()
        while not _stop and time.time() < t_end:
            now = time.time()
            try:
                text = subprocess.run(cmd, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL,
                                      universal_newlines=True).stdout
            except OSError:
                text = ""
            for s in parse_ss_output(text):
                if s.get("cwnd") is None:
                    continue
                w.writerow([
                    "%.4f" % now, s["local_port"], s["peer_port"], s["ca"],
                    s["cwnd"], "" if s["ssthresh"] is None else s["ssthresh"],
                    "" if s["rtt_ms"] is None else s["rtt_ms"],
                    "" if s["rttvar_ms"] is None else s["rttvar_ms"],
                    "" if s["minrtt_ms"] is None else s["minrtt_ms"],
                    s["bytes_acked"], s["retrans_total"], s["unacked"],
                    "" if s["mss"] is None else s["mss"],
                    "" if s["delivery_rate_bps"] is None else "%.1f" % s["delivery_rate_bps"],
                    "" if s["pacing_rate_bps"] is None else "%.1f" % s["pacing_rate_bps"],
                ])
            f.flush()
            next_t += a.interval
            delay = next_t - time.time()
            if delay > 0:
                time.sleep(delay)
            else:                      # we fell behind: do not try to catch up
                next_t = time.time()


if __name__ == "__main__":
    main()
