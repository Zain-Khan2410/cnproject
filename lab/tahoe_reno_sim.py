#!/usr/bin/env python3
"""
tahoe_reno_sim.py - a small round-based simulator of TCP Tahoe and TCP Reno.

The unit of time is one "transmission round" (one RTT): in each round the
sender sends a whole window of cwnd segments. Rules (RFC 5681 / Kurose-Ross 3.7):

  slow start          (cwnd <  ssthresh): cwnd doubles every round
                                          (but does not jump past ssthresh)
  congestion avoidance(cwnd >= ssthresh): cwnd += 1 MSS every round
  loss by 3 dup ACKs:  ssthresh = cwnd / 2
                       Tahoe -> cwnd = 1           (back to slow start)
                       Reno  -> cwnd = ssthresh + 3 (textbook fast recovery)
                                or cwnd = ssthresh (--deflate, like Linux after recovery)
  loss by timeout:     ssthresh = cwnd / 2, cwnd = 1 (both variants)

Two modes:

  textbook   reproduces Kurose & Ross Figure 3.53: ssthresh starts at 8,
             a triple-duplicate-ACK loss happens in round 8 (cwnd = 12).
                 python3 lab/tahoe_reno_sim.py textbook

  bottleneck a loss happens whenever cwnd is larger than what the path can
             hold (BDP + buffer, in packets). The round length grows with the
             queue: RTT = max(base RTT, cwnd x packet time), so the output can
             be drawn against seconds and put next to a kernel Reno trace.
                 python3 lab/tahoe_reno_sim.py bottleneck --rtt 50 --buf 1.0
"""
import argparse
import csv
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C  # noqa: E402

WIRE_BYTES = 1514          # one full Ethernet frame as counted by tbf


def simulate(variant, rounds, init_cwnd=1.0, init_ssthresh=8.0, loss_rounds=None,
             capacity_pkts=None, base_rtt_s=None, pkt_time_s=None,
             reno_deflate=False, timeout_rounds=None):
    """Return a list of dicts: round, time_s, cwnd, ssthresh, event."""
    assert variant in ("tahoe", "reno")
    loss_rounds = set(loss_rounds or [])
    timeout_rounds = set(timeout_rounds or [])
    cwnd, ssthresh, t = float(init_cwnd), float(init_ssthresh), 0.0
    out = []
    for r in range(1, rounds + 1):
        event = ""
        if r in timeout_rounds:
            event = "timeout"
        elif r in loss_rounds or (capacity_pkts is not None and cwnd > capacity_pkts):
            event = "3dupack"
        out.append({"round": r, "time_s": t, "cwnd": cwnd,
                    "ssthresh": ssthresh, "event": event})
        if base_rtt_s is not None:
            t += max(base_rtt_s, cwnd * pkt_time_s)        # RTT grows with the queue
        # --- update the window for the next round
        if event == "timeout":
            ssthresh = max(cwnd // 2, 2)
            cwnd = 1.0
        elif event == "3dupack":
            ssthresh = max(cwnd // 2, 2)
            if variant == "tahoe":
                cwnd = 1.0
            else:
                cwnd = ssthresh if reno_deflate else ssthresh + 3
        elif cwnd < ssthresh:
            cwnd = min(cwnd * 2, ssthresh)                 # slow start
        else:
            cwnd = cwnd + 1                                # congestion avoidance
    return out


def textbook():
    kw = dict(rounds=15, init_cwnd=1, init_ssthresh=8, loss_rounds=[8])
    return simulate("tahoe", **kw), simulate("reno", **kw)


def bottleneck(rtt_ms, buf_mult, duration_s, rate_mbit=C.RATE_MBIT, variant="reno"):
    pkt_time = WIRE_BYTES * 8.0 / (rate_mbit * 1e6)
    bdp_pkts = C.bdp_bytes(rtt_ms, rate_mbit) / WIRE_BYTES
    buf_pkts = C.buffer_bytes(rtt_ms, buf_mult, rate_mbit) / WIRE_BYTES
    capacity = bdp_pkts + buf_pkts
    rounds = int(duration_s / (rtt_ms / 1000.0)) + 1
    res = simulate(variant, rounds, init_cwnd=10, init_ssthresh=float("inf"),
                   capacity_pkts=capacity, base_rtt_s=rtt_ms / 1000.0,
                   pkt_time_s=pkt_time, reno_deflate=True)
    res = [r for r in res if r["time_s"] <= duration_s]
    return res, {"bdp_pkts": bdp_pkts, "buffer_pkts": buf_pkts, "capacity_pkts": capacity}


def save_csv(rows, path):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["round", "time_s", "cwnd", "ssthresh", "event"])
        w.writeheader()
        w.writerows(rows)


def plot_textbook(tahoe, reno, out_png):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(8, 5))
    ax.plot([r["round"] for r in tahoe], [r["cwnd"] for r in tahoe], "o--",
            color="#d62728", label="TCP Tahoe")
    ax.plot([r["round"] for r in reno], [r["cwnd"] for r in reno], "s-",
            color="#1f77b4", label="TCP Reno")
    ax.step([r["round"] for r in reno], [r["ssthresh"] for r in reno], where="post",
            color="gray", ls=":", label="ssthresh")
    for r in reno:
        if r["event"]:
            ax.annotate("triple duplicate ACK", (r["round"], r["cwnd"]),
                        xytext=(r["round"] + 0.5, r["cwnd"] + 2),
                        arrowprops=dict(arrowstyle="->"))
    ax.set_xlabel("Transmission round")
    ax.set_ylabel("Congestion window (segments)")
    ax.set_title("Tahoe vs Reno (simulator) - compare with Kurose & Ross Fig. 3.53")
    ax.set_xticks(range(1, len(reno) + 1))
    ax.grid(alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(out_png, dpi=120)
    plt.close(fig)
    return out_png


def plot_bottleneck(tahoe, reno, info, rtt_ms, buf_mult, out_png):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(10, 4.5))
    ax.plot([r["time_s"] for r in reno], [r["cwnd"] for r in reno], color="#1f77b4",
            label="Reno (sim)")
    ax.plot([r["time_s"] for r in tahoe], [r["cwnd"] for r in tahoe], color="#d62728",
            alpha=0.6, label="Tahoe (sim)")
    ax.axhline(info["capacity_pkts"], color="k", ls=":", label="BDP + buffer")
    ax.axhline(info["bdp_pkts"], color="gray", ls="--", label="BDP")
    ax.set_xlabel("time (s)")
    ax.set_ylabel("cwnd (packets)")
    ax.set_title("Simulator, %d Mbit/s, RTT %d ms, buffer %.1f x BDP"
                 % (C.RATE_MBIT, rtt_ms, buf_mult))
    ax.grid(alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(out_png, dpi=120)
    plt.close(fig)
    return out_png


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["textbook", "bottleneck"])
    ap.add_argument("--rtt", type=int, default=50)
    ap.add_argument("--buf", type=float, default=1.0)
    ap.add_argument("--duration", type=float, default=60)
    ap.add_argument("--out", default=os.path.join(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))), "results", "simulator"))
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)

    if a.mode == "textbook":
        tahoe, reno = textbook()
        print("round : " + " ".join("%3d" % r["round"] for r in reno))
        print("Tahoe : " + " ".join("%3g" % r["cwnd"] for r in tahoe))
        print("Reno  : " + " ".join("%3g" % r["cwnd"] for r in reno))
        save_csv(tahoe, os.path.join(a.out, "textbook_tahoe.csv"))
        save_csv(reno, os.path.join(a.out, "textbook_reno.csv"))
        print("wrote", plot_textbook(tahoe, reno, os.path.join(a.out, "textbook.png")))
    else:
        reno, info = bottleneck(a.rtt, a.buf, a.duration, variant="reno")
        tahoe, _ = bottleneck(a.rtt, a.buf, a.duration, variant="tahoe")
        print("BDP = %.1f pkts, buffer = %.1f pkts, loss when cwnd > %.1f pkts"
              % (info["bdp_pkts"], info["buffer_pkts"], info["capacity_pkts"]))
        tag = "rtt%d_buf%.1f" % (a.rtt, a.buf)
        save_csv(reno, os.path.join(a.out, "bottleneck_reno_%s.csv" % tag))
        save_csv(tahoe, os.path.join(a.out, "bottleneck_tahoe_%s.csv" % tag))
        print("wrote", plot_bottleneck(tahoe, reno, info, a.rtt, a.buf,
                                       os.path.join(a.out, "bottleneck_%s.png" % tag)))


if __name__ == "__main__":
    main()
