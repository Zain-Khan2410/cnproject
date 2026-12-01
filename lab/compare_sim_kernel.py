#!/usr/bin/env python3
"""
compare_sim_kernel.py - put the simulator's Reno next to a real kernel Reno trace.

    python3 lab/compare_sim_kernel.py results/E1/rtt50_buf1.0_reno_run1

Reads the run's meta.json (RTT, buffer) and flow1_ss.csv (kernel cwnd every
50 ms), runs the simulator in bottleneck mode with the SAME RTT and buffer,
and draws:  left  = textbook figure (Tahoe and Reno by transmission round)
            right = kernel Reno cwnd vs simulated Reno cwnd over time
"""
import argparse
import json
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tahoe_reno_sim as S  # noqa: E402
from parsers import load_ss_csv  # noqa: E402


def compare(run_dir, out_png=None):
    with open(os.path.join(run_dir, "meta.json")) as f:
        meta = json.load(f)
    cc = meta["flows"][0]["cc"]
    if cc != "reno":
        print("WARNING: this run used %s, not reno" % cc)
    rows = load_ss_csv(os.path.join(run_dir, "flow1_ss.csv"))
    t0 = meta["t_start"]
    kt = [r["t_epoch"] - t0 for r in rows]
    kc = [r["cwnd"] for r in rows]
    sim, info = S.bottleneck(meta["rtt_ms"], meta["buf_mult"], meta["duration"])
    tahoe, reno = S.textbook()

    fig, ax = plt.subplots(1, 2, figsize=(15, 5), gridspec_kw={"width_ratios": [1, 2]})
    ax[0].plot([r["round"] for r in tahoe], [r["cwnd"] for r in tahoe], "o--",
               color="#d62728", label="Tahoe")
    ax[0].plot([r["round"] for r in reno], [r["cwnd"] for r in reno], "s-",
               color="#1f77b4", label="Reno")
    ax[0].set_title("Simulator: textbook scenario (ssthresh=8, loss in round 8)")
    ax[0].set_xlabel("transmission round")
    ax[0].set_ylabel("cwnd (segments)")
    ax[0].legend()
    ax[0].grid(alpha=0.3)

    ax[1].plot(kt, kc, color="#1f77b4", lw=1, label="Linux kernel %s (ss, 50 ms)" % cc)
    ax[1].plot([r["time_s"] for r in sim], [r["cwnd"] for r in sim], color="#ff7f0e",
               lw=1.5, label="simulated Reno (round model)")
    ax[1].axhline(info["capacity_pkts"], color="k", ls=":", lw=1, label="BDP + buffer")
    ax[1].axhline(info["bdp_pkts"], color="gray", ls="--", lw=1, label="BDP")
    ax[1].set_title("Kernel vs simulator, RTT %d ms, buffer %.1f x BDP"
                    % (meta["rtt_ms"], meta["buf_mult"]))
    ax[1].set_xlabel("time (s)")
    ax[1].set_ylabel("cwnd (packets)")
    ax[1].legend(fontsize=8)
    ax[1].grid(alpha=0.3)
    fig.tight_layout()
    out_png = out_png or os.path.join(run_dir, "sim_vs_kernel.png")
    fig.savefig(out_png, dpi=120)
    plt.close(fig)
    return out_png


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run_dir", help="a run folder of a reno flow")
    ap.add_argument("--out")
    a = ap.parse_args()
    print("wrote", compare(a.run_dir, a.out))


if __name__ == "__main__":
    main()
