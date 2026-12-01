#!/usr/bin/env python3
"""
analyze.py - turn the raw run folders into tables and graphs.

    python3 lab/analyze.py --results results

Produces in results/:
  runs_all.csv            one row per run (every metric)
  summary_E1.csv / .md    mean and std over the 3 runs of each condition
  summary_E2.csv / .md
  summary_E3.csv / .md
  plots/E1_bars.png       throughput, utilization, queueing delay, retransmissions
  plots/E2_bars.png
  plots/E3_fairness.png   Jain's index and per-flow throughput
  plots/traces/*.png      cwnd / RTT / queue traces of run 1 of every condition

Metrics (per flow):
  throughput      iperf3 receiver goodput (bit/s)
  utilization     throughput / bottleneck rate (max ~95.6 %: headers are not goodput)
  qdelay_ss       mean of (smoothed RTT - min RTT) from the ss samples
  qdelay_tc       mean of (tc backlog bytes x 8 / rate) at the bottleneck
  p95 values      95th percentile of the same series
  retransmits     iperf3 retransmission count (sender side)
  drops           packets dropped by the tbf queue during the run
  jain            Jain's fairness index of the two flows (E3)
Std is the sample standard deviation (ddof = 1) over the repeated runs.
"""
import argparse
import csv
import glob
import json
import os
import sys

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

LAB_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, LAB_DIR)
import config as C  # noqa: E402
from parsers import jain_index  # noqa: E402
from plot_run import load_run, plot_run  # noqa: E402

ALGO_COLORS = {"reno": "#1f77b4", "cubic": "#ff7f0e", "bbr": "#2ca02c"}


def run_metrics(run_dir):
    meta, flows, q = load_run(run_dir)
    rate = meta.get("rate_mbit", C.RATE_MBIT) * 1e6
    row = {"exp": meta.get("exp", "demo"), "condition": meta.get("condition", ""),
           "run": meta.get("run", 1), "rtt_ms": meta["rtt_ms"],
           "buf_mult": meta["buf_mult"], "buffer_bytes": meta["buffer_bytes"],
           "pair": meta.get("pair") or "", "dir": run_dir}

    tputs = []
    for i, fl in enumerate(flows, 1):
        p = "f%d_" % i
        ip = fl["iperf"]
        tputs.append(ip["throughput_bps"])
        row[p + "cc"] = fl["spec"]["cc"]
        row[p + "throughput_mbps"] = ip["throughput_bps"] / 1e6
        row[p + "retransmits"] = ip["retransmits"]
        rtts = np.array([r["rtt_ms"] for r in fl["ss"] if r["rtt_ms"] not in (None, "")],
                        dtype=float)
        mins = [r["minrtt_ms"] for r in fl["ss"] if r["minrtt_ms"] not in (None, "")]
        if len(rtts):
            base = min(mins) if mins else rtts.min()
            qd = np.clip(rtts - base, 0, None)
            row[p + "base_rtt_ms"] = base
            row[p + "mean_rtt_ms"] = float(rtts.mean())
            row[p + "qdelay_ss_ms"] = float(qd.mean())
            row[p + "qdelay_ss_p95_ms"] = float(np.percentile(qd, 95))
            row[p + "mean_cwnd"] = float(np.mean([r["cwnd"] for r in fl["ss"]]))
        else:
            for k in ("base_rtt_ms", "mean_rtt_ms", "qdelay_ss_ms",
                      "qdelay_ss_p95_ms", "mean_cwnd"):
                row[p + k] = float("nan")

    row["n_flows"] = len(flows)
    row["throughput_mbps"] = sum(tputs) / 1e6
    row["utilization_pct"] = 100.0 * sum(tputs) / rate
    row["retransmits"] = sum(row["f%d_retransmits" % i] for i in range(1, len(flows) + 1))
    row["jain"] = jain_index(tputs) if len(flows) > 1 else float("nan")
    if q:
        qd = np.array([r["backlog_bytes"] * 8.0 / rate * 1000 for r in q])
        row["qdelay_tc_ms"] = float(qd.mean())
        row["qdelay_tc_p95_ms"] = float(np.percentile(qd, 95))
        row["drops"] = q[-1]["dropped"] - q[0]["dropped"]
    else:
        row["qdelay_tc_ms"] = row["qdelay_tc_p95_ms"] = float("nan")
        row["drops"] = float("nan")
    # single-flow shortcuts
    if len(flows) == 1:
        row["algo"] = row["f1_cc"]
        row["qdelay_ss_ms"] = row["f1_qdelay_ss_ms"]
        row["qdelay_ss_p95_ms"] = row["f1_qdelay_ss_p95_ms"]
    else:
        row["algo"] = row["pair"]
    return row


def write_csv(path, rows):
    keys = []
    for r in rows:
        for k in r:
            if k not in keys:
                keys.append(k)
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        for r in rows:
            w.writerow(r)


def summarize(rows, metrics, group_keys):
    groups = {}
    for r in rows:
        groups.setdefault(tuple(r[k] for k in group_keys), []).append(r)
    out = []
    def order(k):   # numbers sort as numbers (20 < 50 < 100), text as text
        return tuple((0, x, "") if isinstance(x, (int, float)) else (1, 0, str(x)) for x in k)

    for key in sorted(groups, key=order):
        g = groups[key]
        s = dict(zip(group_keys, key))
        s["runs"] = len(g)
        for m in metrics:
            vals = np.array([r.get(m, np.nan) for r in g], dtype=float)
            vals = vals[~np.isnan(vals)]
            s[m + "_mean"] = float(vals.mean()) if len(vals) else float("nan")
            s[m + "_std"] = float(vals.std(ddof=1)) if len(vals) > 1 else 0.0
        out.append(s)
    return out


def write_md(path, title, summary, group_keys, metrics):
    lines = ["## " + title, "",
             "| " + " | ".join(group_keys + metrics) + " |",
             "|" + "---|" * (len(group_keys) + len(metrics))]
    for s in summary:
        cells = [str(s[k]) for k in group_keys]
        cells += ["%.2f ± %.2f" % (s[m + "_mean"], s[m + "_std"]) for m in metrics]
        lines.append("| " + " | ".join(cells) + " |")
    text = "\n".join(lines) + "\n"
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    print(text)


def bar_plot(summary, xkey, xvals, series_key, series_vals, metrics, labels, title, out,
             xfmt="%s"):
    fig, axes = plt.subplots(1, len(metrics), figsize=(4.2 * len(metrics), 4))
    width = 0.8 / len(series_vals)
    x = np.arange(len(xvals))
    for ai, (m, lab) in enumerate(zip(metrics, labels)):
        ax = axes[ai]
        for si, sv in enumerate(series_vals):
            means, stds = [], []
            for xv in xvals:
                hit = [s for s in summary if s[xkey] == xv and s[series_key] == sv]
                means.append(hit[0][m + "_mean"] if hit else np.nan)
                stds.append(hit[0][m + "_std"] if hit else 0)
            ax.bar(x + (si - (len(series_vals) - 1) / 2.0) * width, means, width,
                   yerr=stds, capsize=3, label=sv,
                   color=ALGO_COLORS.get(sv, None))
        ax.set_xticks(x)
        ax.set_xticklabels([xfmt % v for v in xvals])
        ax.set_xlabel(xkey)
        ax.set_title(lab)
        ax.grid(axis="y", alpha=0.3)
    axes[0].legend(fontsize=8)
    fig.suptitle(title)
    fig.tight_layout()
    fig.savefig(out, dpi=120)
    plt.close(fig)
    print("wrote", out)


def trace_grid(run_dirs, titles, out, suptitle):
    """cwnd and queueing delay of several single-flow runs, one row each."""
    fig, ax = plt.subplots(len(run_dirs), 2, figsize=(12, 3 * len(run_dirs)), squeeze=False)
    for i, (d, ttl) in enumerate(zip(run_dirs, titles)):
        meta, flows, q = load_run(d)
        t0 = meta["t_start"]
        rate = meta.get("rate_mbit", C.RATE_MBIT) * 1e6
        for fl in flows:
            ax[i][0].plot([r["t_epoch"] - t0 for r in fl["ss"]],
                          [r["cwnd"] for r in fl["ss"]], lw=1,
                          color=ALGO_COLORS.get(fl["spec"]["cc"]))
        ax[i][1].plot([r["t"] for r in q],
                      [r["backlog_bytes"] * 8.0 / rate * 1000 for r in q], lw=1,
                      color="#555555")
        ax[i][0].set_ylabel("cwnd (pkts)")
        ax[i][1].set_ylabel("queue delay (ms)")
        ax[i][0].set_title(ttl + " - cwnd", fontsize=9)
        ax[i][1].set_title(ttl + " - bottleneck queueing delay", fontsize=9)
        for a in ax[i]:
            a.grid(alpha=0.3)
    ax[-1][0].set_xlabel("time (s)")
    ax[-1][1].set_xlabel("time (s)")
    fig.suptitle(suptitle)
    fig.tight_layout()
    fig.savefig(out, dpi=110)
    plt.close(fig)
    print("wrote", out)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--results", default=os.path.join(os.path.dirname(LAB_DIR), "results"))
    ap.add_argument("--no-traces", action="store_true")
    a = ap.parse_args()
    res = a.results
    plots = os.path.join(res, "plots")
    traces = os.path.join(plots, "traces")
    os.makedirs(traces, exist_ok=True)

    rows = []
    for meta_path in sorted(glob.glob(os.path.join(res, "E*", "*", "meta.json"))):
        d = os.path.dirname(meta_path)
        try:
            rows.append(run_metrics(d))
        except Exception as e:
            print("skipping %s: %s" % (d, e))
    if not rows:
        sys.exit("No finished runs found in %s" % res)
    write_csv(os.path.join(res, "runs_all.csv"), rows)
    print("%d runs analysed" % len(rows))

    single_metrics = ["throughput_mbps", "utilization_pct", "qdelay_ss_ms",
                      "qdelay_tc_ms", "qdelay_tc_p95_ms", "retransmits", "drops"]
    for exp, xkey in (("E1", "rtt_ms"), ("E2", "buf_mult")):
        er = [r for r in rows if r["exp"] == exp]
        if not er:
            continue
        keys = [xkey, "algo"]
        summ = summarize(er, single_metrics, keys)
        write_csv(os.path.join(res, "summary_%s.csv" % exp), summ)
        write_md(os.path.join(res, "summary_%s.md" % exp),
                 "%s summary (mean ± std over runs)" % exp, summ, keys, single_metrics)
        xvals = sorted(set(r[xkey] for r in er))
        algos = [x for x in C.ALGOS if any(r["algo"] == x for r in er)]
        bar_plot(summ, xkey, xvals, "algo", algos,
                 ["throughput_mbps", "utilization_pct", "qdelay_tc_ms", "retransmits"],
                 ["Throughput (Mbit/s)", "Link utilization (%)",
                  "Mean queueing delay (ms)", "Retransmissions"],
                 "%s: single flow, %s" % (exp, "buffer 1 x BDP" if exp == "E1" else
                                          "RTT %d ms" % C.E2_RTT_MS),
                 os.path.join(plots, "%s_bars.png" % exp),
                 xfmt="%g ms" if exp == "E1" else "%g x BDP")
        if not a.no_traces:
            for xv in xvals:
                ds, ts = [], []
                for al in algos:
                    hit = [r for r in er if r[xkey] == xv and r["algo"] == al and r["run"] == 1]
                    if hit:
                        ds.append(hit[0]["dir"])
                        ts.append(al)
                if ds:
                    name = "%s_%s%g" % (exp, "rtt" if exp == "E1" else "buf", xv)
                    trace_grid(ds, ts, os.path.join(traces, name + ".png"),
                               "%s, %s = %g" % (exp, xkey, xv))

    e3 = [r for r in rows if r["exp"] == "E3"]
    if e3:
        m3 = ["f1_throughput_mbps", "f2_throughput_mbps", "jain", "throughput_mbps",
              "utilization_pct", "qdelay_tc_ms", "f1_retransmits", "f2_retransmits"]
        summ = summarize(e3, m3, ["rtt_ms", "pair"])
        write_csv(os.path.join(res, "summary_E3.csv"), summ)
        write_md(os.path.join(res, "summary_E3.md"),
                 "E3 summary (flow1 = first algorithm, flow2 = second)",
                 summ, ["rtt_ms", "pair"], m3)
        rtts = sorted(set(r["rtt_ms"] for r in e3))
        pairs = ["%s_vs_%s" % p for p in C.PAIRS if any(r["pair"] == "%s_vs_%s" % p for r in e3)]
        fig, axes = plt.subplots(1, len(pairs) + 1, figsize=(4.5 * (len(pairs) + 1), 4))
        x = np.arange(len(rtts))
        w = 0.8 / len(pairs)
        for i, pr in enumerate(pairs):
            means = [next((s["jain_mean"] for s in summ if s["rtt_ms"] == r and s["pair"] == pr), np.nan) for r in rtts]
            stds = [next((s["jain_std"] for s in summ if s["rtt_ms"] == r and s["pair"] == pr), 0) for r in rtts]
            axes[0].bar(x + (i - (len(pairs) - 1) / 2.0) * w, means, w, yerr=stds, capsize=3, label=pr)
        axes[0].set_ylim(0.5, 1.02)
        axes[0].set_xticks(x)
        axes[0].set_xticklabels(["%d ms" % r for r in rtts])
        axes[0].set_title("Jain's fairness index")
        axes[0].legend(fontsize=8)
        for j, pr in enumerate(pairs, 1):
            a1, a2 = pr.split("_vs_")
            f1 = [next((s["f1_throughput_mbps_mean"] for s in summ if s["rtt_ms"] == r and s["pair"] == pr), np.nan) for r in rtts]
            f2 = [next((s["f2_throughput_mbps_mean"] for s in summ if s["rtt_ms"] == r and s["pair"] == pr), np.nan) for r in rtts]
            e1 = [next((s["f1_throughput_mbps_std"] for s in summ if s["rtt_ms"] == r and s["pair"] == pr), 0) for r in rtts]
            e2 = [next((s["f2_throughput_mbps_std"] for s in summ if s["rtt_ms"] == r and s["pair"] == pr), 0) for r in rtts]
            axes[j].bar(x - 0.2, f1, 0.4, yerr=e1, capsize=3, label="flow1 " + a1,
                        color=ALGO_COLORS.get(a1))
            axes[j].bar(x + 0.2, f2, 0.4, yerr=e2, capsize=3, label="flow2 " + a2,
                        color=ALGO_COLORS.get(a2), alpha=0.6, hatch="//")
            axes[j].set_xticks(x)
            axes[j].set_xticklabels(["%d ms" % r for r in rtts])
            axes[j].set_title(pr.replace("_", " ") + " (Mbit/s)")
            axes[j].legend(fontsize=8)
        for ax in axes:
            ax.grid(axis="y", alpha=0.3)
            ax.set_xlabel("RTT")
        fig.suptitle("E3: two competing flows, buffer 1 x BDP")
        fig.tight_layout()
        out = os.path.join(plots, "E3_fairness.png")
        fig.savefig(out, dpi=120)
        plt.close(fig)
        print("wrote", out)
        if not a.no_traces:
            for r in e3:
                if r["run"] == 1:
                    plot_run(r["dir"], os.path.join(traces, "E3_rtt%d_%s.png"
                                                    % (r["rtt_ms"], r["pair"])))


if __name__ == "__main__":
    main()
