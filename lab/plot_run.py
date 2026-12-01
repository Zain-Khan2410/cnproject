#!/usr/bin/env python3
"""
plot_run.py - plot ONE run: cwnd, RTT, bottleneck queueing delay, throughput.

    python3 lab/plot_run.py results/E1/rtt50_buf1.0_cubic_run1
    -> results/E1/rtt50_buf1.0_cubic_run1/trace.png

Does not need Mininet, so it also works on Windows after copying results.
"""
import argparse
import csv
import json
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parsers import load_ss_csv, parse_iperf_json  # noqa: E402

COLORS = {"flow1": "#1f77b4", "flow2": "#d62728"}


def load_run(run_dir):
    with open(os.path.join(run_dir, "meta.json")) as f:
        meta = json.load(f)
    t0 = meta["t_start"]
    flows = []
    for fl in meta["flows"]:
        ss_path = os.path.join(run_dir, "%s_ss.csv" % fl["name"])
        rows = load_ss_csv(ss_path) if os.path.exists(ss_path) else []
        rows = [r for r in rows if t0 <= r["t_epoch"] <= meta["t_end"] + 0.5]
        with open(os.path.join(run_dir, "%s_iperf.json" % fl["name"])) as f:
            ip = parse_iperf_json(f.read())
        flows.append({"spec": fl, "ss": rows, "iperf": ip})
    q = []
    qpath = os.path.join(run_dir, "qdisc.csv")
    if os.path.exists(qpath):
        with open(qpath, newline="") as f:
            for r in csv.DictReader(f):
                t = float(r["t_epoch"])
                if t0 <= t <= meta["t_end"] + 0.5:
                    q.append({"t": t - t0, "backlog_bytes": int(r["backlog_bytes"]),
                              "dropped": int(r["dropped"])})
    return meta, flows, q


def plot_run(run_dir, out_png=None):
    meta, flows, q = load_run(run_dir)
    t0 = meta["t_start"]
    rate_bps = meta.get("rate_mbit", 10) * 1e6
    fig, ax = plt.subplots(4, 1, figsize=(10, 11), sharex=True)

    for fl in flows:
        name = fl["spec"]["name"]
        label = "%s (%s)" % (fl["spec"]["cc"], name)
        c = COLORS.get(name, None)
        t = [r["t_epoch"] - t0 for r in fl["ss"]]
        ax[0].plot(t, [r["cwnd"] for r in fl["ss"]], color=c, lw=1, label=label + " cwnd")
        ss_t = [r["t_epoch"] - t0 for r in fl["ss"] if r["ssthresh"] not in (None, "")]
        ss_v = [r["ssthresh"] for r in fl["ss"] if r["ssthresh"] not in (None, "")]
        if ss_v and max(ss_v) < 100000:
            ax[0].plot(ss_t, ss_v, color=c, lw=1, ls="--", alpha=0.6,
                       label=label + " ssthresh")
        ax[1].plot(t, [float("nan") if r["rtt_ms"] in (None, "") else r["rtt_ms"]
                       for r in fl["ss"]], color=c, lw=1, label=label)
        ivs = fl["iperf"]["intervals"]
        ax[3].step([iv["end"] for iv in ivs], [iv["bps"] / 1e6 for iv in ivs],
                   where="post", color=c, label=label)

    ax[1].axhline(meta["rtt_ms"], color="k", ls=":", lw=1, label="base RTT (netem)")
    if q:
        ax[2].plot([r["t"] for r in q],
                   [r["backlog_bytes"] * 8.0 / rate_bps * 1000 for r in q],
                   color="#2ca02c", lw=1, label="queue at R1 (tc backlog)")
        full_ms = meta["buffer_bytes"] * 8.0 / rate_bps * 1000
        ax[2].axhline(full_ms, color="k", ls=":", lw=1, label="buffer full (%.0f ms)" % full_ms)
    ax[3].axhline(meta.get("rate_mbit", 10), color="k", ls=":", lw=1, label="link rate")

    ax[0].set_ylabel("cwnd (packets)")
    ax[1].set_ylabel("smoothed RTT (ms)")
    ax[2].set_ylabel("queueing delay (ms)")
    ax[3].set_ylabel("throughput (Mbit/s)")
    ax[3].set_xlabel("time since flow start (s)")
    for a in ax:
        a.grid(alpha=0.3)
        a.legend(fontsize=8, loc="upper right")
    algos = " vs ".join(f["spec"]["cc"] for f in flows)
    fig.suptitle("%s  |  %s  |  RTT %d ms, buffer %.1f x BDP (%d B), run %s"
                 % (meta.get("exp", "demo"), algos, meta["rtt_ms"], meta["buf_mult"],
                    meta["buffer_bytes"], meta.get("run", "-")))
    fig.tight_layout()
    out_png = out_png or os.path.join(run_dir, "trace.png")
    fig.savefig(out_png, dpi=120)
    plt.close(fig)
    return out_png


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("run_dir")
    ap.add_argument("--out")
    a = ap.parse_args()
    print(plot_run(a.run_dir, a.out))


if __name__ == "__main__":
    main()
