#!/usr/bin/env python3
"""
make_report.py - builds Technical_Report.pdf from YOUR measured results.

    python3 lab/make_report.py                       # uses results/
    python3 lab/make_report.py --results results_quick

Every number, table and result sentence in the PDF is computed from the run
folders (meta.json, iperf3 JSON, ss/tc samples) and the capture analyses; the
text only describes what the data shows. Experiments that were not run are
reported as "not performed". Figures are taken from results/plots,
results/simulator, captures/ and screenshots/ (run make_deliverables.sh first).

Needs:  sudo apt install -y python3-reportlab
"""
import argparse
import glob
import json
import os
import re
import sys
import time

LAB = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(LAB)
sys.path.insert(0, LAB)
import config as C  # noqa: E402

try:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph,  # noqa: F401
                                    SimpleDocTemplate, Spacer, Table, TableStyle)
except ImportError:
    sys.exit("reportlab is missing. Install it with:  sudo apt install -y python3-reportlab")

import numpy as np  # noqa: E402
import analyze as A  # noqa: E402

TEAM = [("Muhammad Zain Khan", "24K-0838"), ("Muhammad Atta Hussain", "24K-0797"),
        ("Muhammad Zamin", "24K-0982")]
TITLE = "TCP Congestion Control Lab: Reno, CUBIC and BBR under Controlled Bottlenecks"
PAGE_W = A4[0] - 3.6 * cm

ss = getSampleStyleSheet()
S = {
    "title": ParagraphStyle("t", parent=ss["Title"], fontSize=15, leading=18, spaceAfter=4),
    "sub": ParagraphStyle("s", parent=ss["Normal"], fontSize=9, alignment=TA_CENTER, leading=11),
    "h1": ParagraphStyle("h1", parent=ss["Heading2"], fontSize=11.5, spaceBefore=7, spaceAfter=3),
    "h2": ParagraphStyle("h2", parent=ss["Heading3"], fontSize=10, spaceBefore=4, spaceAfter=2),
    "p": ParagraphStyle("p", parent=ss["Normal"], fontSize=9, leading=11.5, spaceAfter=3),
    "b": ParagraphStyle("b", parent=ss["Normal"], fontSize=9, leading=11.5, leftIndent=10,
                        bulletIndent=2, spaceAfter=1),
    "cap": ParagraphStyle("c", parent=ss["Italic"], fontSize=8, leading=10, alignment=TA_CENTER,
                          spaceAfter=5),
    "code": ParagraphStyle("code", parent=ss["Code"], fontSize=7.5, leading=9, spaceAfter=4),
    "cell": ParagraphStyle("cell", parent=ss["Normal"], fontSize=7.5, leading=9),
}


def esc(t):
    return str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def P(text, st="p"):
    return Paragraph(text, S[st])


def bullets(items):
    return [Paragraph(t, S["b"], bulletText="•") for t in items]


def fig(path, width_cm, caption, max_h_cm=None):
    if not path or not os.path.exists(path):
        return []
    from PIL import Image as PI
    w, h = PI.open(path).size
    width = width_cm * cm
    height = width * h / float(w)
    if max_h_cm and height > max_h_cm * cm:
        height = max_h_cm * cm
        width = height * w / float(h)
    return [KeepTogether([Image(path, width=width, height=height), P(caption, "cap")])]


def table(rows, col_w=None, header=True):
    data = [[Paragraph(esc(c) if not str(c).startswith("<") else str(c), S["cell"]) for c in r]
            for r in rows]
    t = Table(data, colWidths=col_w, repeatRows=1 if header else 0)
    st = [("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
          ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
          ("TOPPADDING", (0, 0), (-1, -1), 1.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]
    if header:
        st.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#dde6f0")))
    t.setStyle(TableStyle(st))
    return t


def ms(m, s, nd=1):
    if m is None or np.isnan(m):
        return "n/a"
    return ("%." + str(nd) + "f ± %." + str(nd) + "f") % (m, s)


# --------------------------------------------------------------------- data
def load(res):
    rows = []
    for mp in sorted(glob.glob(os.path.join(res, "E*", "*", "meta.json"))):
        try:
            row = A.run_metrics(os.path.dirname(mp))
            with open(mp) as f:
                row["duration"] = json.load(f).get("duration") or 1
            row["retrans_per_s"] = row["retransmits"] / float(row["duration"])
            rows.append(row)
        except Exception as e:  # a broken run is reported, not hidden
            print("skipping %s: %s" % (mp, e))
    durations = {}
    for mp in glob.glob(os.path.join(res, "E*", "*", "meta.json")):
        with open(mp) as f:
            m = json.load(f)
        durations.setdefault(m.get("exp"), set()).add(m.get("duration"))
    return rows, durations


SINGLE = ["throughput_mbps", "utilization_pct", "qdelay_tc_ms", "qdelay_tc_p95_ms",
          "qdelay_ss_ms", "retransmits", "retrans_per_s", "drops"]
PAIRM = ["f1_throughput_mbps", "f2_throughput_mbps", "jain", "utilization_pct",
         "qdelay_tc_ms", "f1_retransmits", "f2_retransmits"]


def summ(rows, exp):
    er = [r for r in rows if r["exp"] == exp]
    if not er:
        return [], []
    if exp == "E3":
        return er, A.summarize(er, PAIRM, ["rtt_ms", "pair"])
    key = "rtt_ms" if exp == "E1" else "buf_mult"
    return er, A.summarize(er, SINGLE, [key, "algo"])


def get(sm, **kw):
    for s in sm:
        if all(s.get(k) == v for k, v in kw.items()):
            return s
    return None


# ------------------------------------------------------------ observations
def single_table(sm, key, xvals, label):
    head = [label, "Algo.", "Throughput (Mbit/s)", "Utilization (%)",
            "Queue delay tc (ms)", "p95 queue (ms)", "RTT-based queue (ms)",
            "Retrans. per s", "Runs"]
    out = [head]
    for xv in xvals:
        for al in C.ALGOS:
            s = get(sm, **{key: xv, "algo": al})
            if not s:
                continue
            out.append([("%g ms" % xv) if key == "rtt_ms" else ("%g x BDP" % xv), al,
                        ms(s["throughput_mbps_mean"], s["throughput_mbps_std"], 2),
                        ms(s["utilization_pct_mean"], s["utilization_pct_std"]),
                        ms(s["qdelay_tc_ms_mean"], s["qdelay_tc_ms_std"]),
                        ms(s["qdelay_tc_p95_ms_mean"], s["qdelay_tc_p95_ms_std"]),
                        ms(s["qdelay_ss_ms_mean"], s["qdelay_ss_ms_std"]),
                        ms(s["retrans_per_s_mean"], s["retrans_per_s_std"], 1), s["runs"]])
    w = PAGE_W
    return table(out, [w * x for x in (.09, .08, .14, .12, .13, .12, .13, .12, .07)])


def _rank(vals, metric, unit, nd, high_word, low_word):
    """'highest with X (a), lowest with Y (b)' or 'similar for all' when the spread is tiny."""
    v = {a: vals[a][metric + "_mean"] for a in vals}
    hi = max(v, key=v.get)
    lo = min(v, key=v.get)
    spread = v[hi] - v[lo]
    fmt = "%." + str(nd) + "f"
    if spread <= max(0.03 * abs(v[hi]), 10 ** -nd):
        return "similar for all algorithms (%s)" % ", ".join(
            "%s %s" % (a, fmt % v[a]) for a in vals) + unit
    return ("%s with <b>%s</b> (%s%s), %s with <b>%s</b> (%s%s)"
            % (high_word, hi, fmt % v[hi], unit, low_word, lo, fmt % v[lo], unit))


def single_observations(sm, key, xvals):
    obs = []
    for xv in xvals:
        vals = {al: get(sm, **{key: xv, "algo": al}) for al in C.ALGOS}
        vals = {k: v for k, v in vals.items() if v}
        if len(vals) < 2:
            continue
        cond = ("RTT %g ms" % xv) if key == "rtt_ms" else ("buffer %g x BDP" % xv)
        obs.append("<b>%s:</b> queueing delay %s; throughput %s; retransmission rate %s."
                   % (cond,
                      _rank(vals, "qdelay_tc_ms", " ms", 1, "highest", "lowest"),
                      _rank(vals, "throughput_mbps", " Mbit/s", 2, "highest", "lowest"),
                      _rank(vals, "retrans_per_s", " /s", 1, "most", "fewest")))
    return obs, None


def pair_table(sm, rtts):
    head = ["RTT", "Pair (flow1 vs flow2)", "Flow 1 (Mbit/s)", "Flow 2 (Mbit/s)", "Jain's index",
            "Utilization (%)", "Queue delay tc (ms)", "Retrans f1 / f2", "Runs"]
    out = [head]
    for r in rtts:
        for a, b in C.PAIRS:
            s = get(sm, rtt_ms=r, pair="%s_vs_%s" % (a, b))
            if not s:
                continue
            out.append(["%g ms" % r, "%s vs %s" % (a, b),
                        ms(s["f1_throughput_mbps_mean"], s["f1_throughput_mbps_std"], 2),
                        ms(s["f2_throughput_mbps_mean"], s["f2_throughput_mbps_std"], 2),
                        ms(s["jain_mean"], s["jain_std"], 3),
                        ms(s["utilization_pct_mean"], s["utilization_pct_std"]),
                        ms(s["qdelay_tc_ms_mean"], s["qdelay_tc_ms_std"]),
                        "%.0f / %.0f" % (s["f1_retransmits_mean"], s["f2_retransmits_mean"]),
                        s["runs"]])
    w = PAGE_W
    return table(out, [w * x for x in (.07, .15, .13, .13, .12, .11, .12, .11, .06)])


def pair_observations(sm, rtts):
    obs = []
    for a, b in C.PAIRS:
        parts = []
        for r in rtts:
            s = get(sm, rtt_ms=r, pair="%s_vs_%s" % (a, b))
            if not s:
                continue
            f1, f2 = s["f1_throughput_mbps_mean"], s["f2_throughput_mbps_mean"]
            if a == b:
                who = "the two %s flows" % a
            else:
                who = ("%s got more (%.0f %% of the total)" % (a, 100 * f1 / (f1 + f2)) if f1 > f2
                       else "%s got more (%.0f %% of the total)" % (b, 100 * f2 / (f1 + f2)))
            parts.append("%g ms: J = %.3f, %s" % (r, s["jain_mean"], who))
        if parts:
            obs.append("<b>%s vs %s</b> - %s." % (a, b, "; ".join(parts)))
    return obs


def expectations(s1, s2, s3):
    """Compare each expectation of the proposal with the data (or say: not tested)."""
    rows = [["Expectation (proposal, section 7)", "What our measurements show", "Verdict"]]

    def add(e, o, v):
        rows.append([e, o, v])

    # 1. Reno/CUBIC delay grows with buffer size (E2)
    if s2:
        parts, ok = [], True
        for al in ("reno", "cubic"):
            v = [get(s2, buf_mult=b, algo=al) for b in C.BUFFER_MULTS]
            if all(v):
                q = [x["qdelay_tc_ms_mean"] for x in v]
                parts.append("%s: %s ms" % (al, " / ".join("%.1f" % x for x in q)))
                ok = ok and all(q[i] < q[i + 1] for i in range(len(q) - 1))
        add("Reno and CUBIC fill the buffer, so their queueing delay grows with buffer size",
            "Mean queueing delay at 0.5 / 1 / 2 x BDP - " + "; ".join(parts),
            "Consistent" if ok else "Partly / not consistent")
    else:
        add("Reno and CUBIC queueing delay grows with buffer size", "E2 not performed", "Not tested")

    # 2. BBR keeps the queue shorter (E1 and E2)
    src = [(s1, "rtt_ms", "RTT %g ms"), (s2, "buf_mult", "%g x BDP")]
    total, wins, det = 0, 0, []
    for sm, key, fmt in src:
        for x in sorted(set(s[key] for s in sm)) if sm else []:
            b = get(sm, **{key: x, "algo": "bbr"})
            o = [get(sm, **{key: x, "algo": a}) for a in ("reno", "cubic")]
            if b and all(o):
                total += 1
                lower = b["qdelay_tc_ms_mean"] < min(z["qdelay_tc_ms_mean"] for z in o)
                wins += lower
                det.append("%s: BBR %.1f vs min(Reno,CUBIC) %.1f ms" % (
                    fmt % x, b["qdelay_tc_ms_mean"], min(z["qdelay_tc_ms_mean"] for z in o)))
    if total:
        add("BBR keeps the queue much shorter and gives lower delay",
            "BBR had the lowest queueing delay in %d of %d conditions (%s)" % (wins, total, "; ".join(det)),
            "Consistent" if wins == total else ("Partly consistent" if wins else "Not consistent"))
    else:
        add("BBR keeps the queue shorter", "no single-flow data", "Not tested")

    # 3. BBR more retransmissions at 0.5 x BDP
    if s2 and get(s2, buf_mult=0.5, algo="bbr"):
        b = get(s2, buf_mult=0.5, algo="bbr")
        o = [get(s2, buf_mult=0.5, algo=a) for a in ("reno", "cubic")]
        o = [x for x in o if x]
        more = all(b["retrans_per_s_mean"] > x["retrans_per_s_mean"] for x in o)
        add("BBR causes more retransmissions when the buffer is only 0.5 x BDP",
            "Retransmissions per second at 0.5 x BDP: BBR %.1f, %s" % (
                b["retrans_per_s_mean"], ", ".join("%s %.1f" % (x["algo"], x["retrans_per_s_mean"]) for x in o)),
            "Consistent" if more else "Not consistent")
    else:
        add("BBR causes more retransmissions at 0.5 x BDP", "E2 not performed", "Not tested")

    # 4. BBR takes more than its fair share vs CUBIC (E3)
    if s3:
        det, n, more = [], 0, 0
        for r in sorted(set(s["rtt_ms"] for s in s3)):
            s = get(s3, rtt_ms=r, pair="cubic_vs_bbr")
            if s:
                n += 1
                more += s["f2_throughput_mbps_mean"] > s["f1_throughput_mbps_mean"]
                det.append("%g ms: BBR %.2f vs CUBIC %.2f Mbit/s" % (
                    r, s["f2_throughput_mbps_mean"], s["f1_throughput_mbps_mean"]))
        add("BBR may take more than its fair share when competing with CUBIC", "; ".join(det),
            "Consistent" if more == n else ("Partly consistent" if more else "Not consistent"))
    else:
        add("BBR may take more than its fair share against CUBIC", "E3 not performed", "Not tested")

    # 5. CUBIC better than Reno at higher RTT (proxy: throughput at the largest RTT, E1)
    if s1:
        hi = max(s["rtt_ms"] for s in s1)
        c, r = get(s1, rtt_ms=hi, algo="cubic"), get(s1, rtt_ms=hi, algo="reno")
        if c and r:
            add("CUBIC recovers faster than Reno at higher RTTs (proxy: throughput at %g ms)" % hi,
                "At %g ms: CUBIC %.2f Mbit/s, Reno %.2f Mbit/s (see also the cwnd traces)"
                % (hi, c["throughput_mbps_mean"], r["throughput_mbps_mean"]),
                "Consistent" if c["throughput_mbps_mean"] > r["throughput_mbps_mean"] else "Not consistent")
    w = PAGE_W
    return table(rows, [w * .33, w * .52, w * .15])


def bbr_note(s1, s2):
    """Explain the measured BBR queue when it was NOT lower than Reno/CUBIC."""
    worse = []
    for sm, key in ((s1, "rtt_ms"), (s2, "buf_mult")):
        for x in (sorted(set(s[key] for s in sm)) if sm else []):
            b = get(sm, **{key: x, "algo": "bbr"})
            o = [get(sm, **{key: x, "algo": a}) for a in ("reno", "cubic")]
            if b and all(o) and b["qdelay_tc_ms_mean"] >= min(z["qdelay_tc_ms_mean"] for z in o):
                worse.append(x)
    if not worse:
        return []
    return [P("<b>Why BBR did not keep the shortest queue here.</b> BBR v1 caps the data in flight at "
              "cwnd_gain x BDP = 2 x BDP. With a bottleneck buffer of only 1 x BDP, the extra 1 x BDP "
              "that BBR keeps in flight sits in the router queue, so the queue stays high for most of the "
              "flow (see the flat BBR queue trace in Figure 3) and only empties during ProbeRTT "
              "(cwnd = 4 packets for about 200 ms every 10 s, visible as the dip in BBR's cwnd). Reno and "
              "CUBIC drain the queue after every loss, so their time-averaged queue is lower even though "
              "their peaks reach the buffer limit. This is the known standing-queue behaviour of BBR v1 "
              "when the buffer is smaller than its 2 x BDP in-flight cap.")]


# ------------------------------------------------------------- topology fig
def topology_png(path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyBboxPatch
    fig, ax = plt.subplots(figsize=(10, 2.9))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 30)
    ax.axis("off")

    def box(x, y, w, h, text, fc):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.3", fc=fc, ec="k", lw=0.8))
        ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=7.5)

    for x, w, t, c in ((1, 27, "Subnet A 10.0.1.0/24", "#e8f1fb"), (33, 34, "Subnet B 10.0.2.0/24", "#fdeee0"),
                       (72, 27, "Subnet C 10.0.3.0/24", "#e9f6e9")):
        ax.add_patch(FancyBboxPatch((x, 1), w, 27, boxstyle="round,pad=0.2", fc=c, ec="none"))
        ax.text(x + w / 2, 26, t, ha="center", fontsize=8, weight="bold")
    box(2, 15, 9, 6, "h1\n10.0.1.10", "white")
    box(2, 4, 9, 6, "h2\n10.0.1.11", "white")
    box(16, 10, 7, 5, "s1", "#dddddd")
    box(29, 7, 11, 11, "R1\n.1.1 | .2.1\nnetem + tbf", "#ffd9a8")
    box(60, 7, 11, 11, "R2\n.2.2 | .3.1", "#ffd9a8")
    box(77, 10, 7, 5, "s2", "#dddddd")
    box(89, 15, 9, 6, "h3\n10.0.3.10\n:5201", "white")
    box(89, 4, 9, 6, "h4\n10.0.3.11\n:5202", "white")
    for (x1, y1, x2, y2) in ((11, 18, 16, 13), (11, 7, 16, 12), (23, 12.5, 29, 12.5),
                             (71, 12.5, 77, 12.5), (84, 13, 89, 18), (84, 12, 89, 7)):
        ax.plot([x1, x2], [y1, y2], "k-", lw=1)
    ax.annotate("", xy=(60, 12.5), xytext=(40, 12.5),
                arrowprops=dict(arrowstyle="-|>", lw=2.5, color="#c0392b"))
    ax.text(50, 14.5, "bottleneck 10 Mbit/s\nRTT 20/50/100 ms\nbuffer 0.5/1/2 x BDP",
            ha="center", fontsize=7, color="#c0392b")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return path


# ------------------------------------------------------------------- report
def build(res, out_pdf):
    rows, durations = load(res)
    if not rows:
        sys.exit("No finished runs in %s - run the experiments first." % res)
    e1, s1 = summ(rows, "E1")
    e2, s2 = summ(rows, "E2")
    e3, s3 = summ(rows, "E3")
    plots = os.path.join(res, "plots")
    sim = os.path.join(res, "simulator")
    caps = os.path.join(ROOT, "captures")
    shots = os.path.join(ROOT, "screenshots")
    tmp = os.path.join(res, "report_assets")
    os.makedirs(tmp, exist_ok=True)

    performed = [e for e, er in (("E1", e1), ("E2", e2), ("E3", e3)) if er]
    durs = sorted(set(d for e in performed for d in durations.get(e, [])))
    runs_per = sorted(set(s["runs"] for s in s1 + s2 + s3))
    n_runs = len(rows)
    dur_txt = " / ".join("%d s" % d for d in durs)

    story = []
    story += [P(esc(TITLE), "title"),
              P("CS3001 Computer Networks - Technical Report - Project No. 10 - FAST-NUCES Karachi, Fall 2026", "sub"),
              P(" | ".join("%s (%s)" % t for t in TEAM), "sub"),
              P("Generated %s from %d measured runs" % (time.strftime("%d %B %Y"), n_runs), "sub"),
              Spacer(1, 6)]

    # Abstract
    ab = ("We built a repeatable routed bottleneck network in Mininet (two Linux routers, three "
          "subnets) and measured the Linux kernel implementations of TCP Reno, CUBIC and BBR on a "
          "10 Mbit/s bottleneck whose delay and buffer size are set with tc netem and tbf. "
          "We ran %d measurements (%s; %s flows; %s run(s) per condition) and recorded throughput, "
          "link utilization, cwnd and RTT every 50 ms, the bottleneck queue, retransmissions and, "
          "for competing flows, Jain's fairness index. A small Tahoe/Reno simulator reproduces the "
          "textbook congestion-window figure and is compared with a kernel Reno trace."
          % (n_runs, ", ".join(performed), dur_txt, "/".join(str(r) for r in runs_per)))
    story += [P("<b>Abstract.</b> " + ab)]

    # 1 Introduction
    story += [P("1. Problem statement and objectives", "h1"),
              P("A TCP sender must choose its sending rate without knowing the path capacity. Reno and "
                "CUBIC treat packet loss as the congestion signal and keep increasing the congestion "
                "window (cwnd) until the router queue overflows; BBR instead estimates the bottleneck "
                "bandwidth and the minimum RTT and tries to keep the queue short. Our objectives were to "
                "build a controlled bottleneck, record real cwnd/RTT traces, measure throughput, "
                "utilization, queueing delay and retransmissions under several RTTs and buffer sizes, "
                "measure fairness between competing algorithms, and validate a Tahoe/Reno simulator.")]

    # 2 Background
    story += [P("2. Background", "h1")]
    story += bullets([
        "<b>Reno (RFC 5681):</b> slow start doubles cwnd every RTT up to ssthresh; congestion avoidance "
        "adds 1 segment per RTT; on 3 duplicate ACKs ssthresh = cwnd/2 and cwnd = ssthresh (AIMD, sawtooth).",
        "<b>CUBIC:</b> loss-based; after a loss cwnd = 0.7 cwnd, then grows as a cubic function of the "
        "time since the loss, so growth does not depend on the RTT. Linux default.",
        "<b>BBR (v1):</b> model-based; paces at the estimated bottleneck bandwidth with cwnd about "
        "2 x BDP, probes bandwidth in 8-RTT cycles and re-measures the min RTT every 10 s (ProbeRTT).",
        "<b>BDP</b> = rate x RTT: 25 KB, 62.5 KB and 125 KB at 20, 50 and 100 ms. Queueing delay = "
        "backlog x 8 / rate. <b>Jain's index</b> J = (sum x)^2 / (n sum x^2), 1 = fair, 0.5 = one of two flows takes all."])

    # 3 Setup
    tp = topology_png(os.path.join(tmp, "topology.png"))
    story += [P("3. Lab setup", "h1")]
    story += fig(tp, 16.5, "Figure 1. Routed dumbbell topology in Mininet (details in ARCHITECTURE.md).")
    story += [table([["Subnet", "Network", "Devices and addresses"],
                     ["A (senders)", "10.0.1.0/24", "h1 10.0.1.10, h2 10.0.1.11, R1 10.0.1.1 (gateway)"],
                     ["B (bottleneck)", "10.0.2.0/24", "R1 10.0.2.1, R2 10.0.2.2"],
                     ["C (receivers)", "10.0.3.0/24", "h3 10.0.3.10 (iperf3 :5201), h4 10.0.3.11 (:5202), R2 10.0.3.1 (gateway)"]],
                    [PAGE_W * .18, PAGE_W * .17, PAGE_W * .65]), Spacer(1, 4)]
    story += [P("All hosts are network namespaces on one Ubuntu VM, so the TCP code is the real kernel "
                "(tcp_reno, tcp_cubic, tcp_bbr). R1 and R2 forward IPv4 with static routes (R1: 10.0.3.0/24 "
                "via 10.0.2.2; R2: 10.0.1.0/24 via 10.0.2.1). The bottleneck is on R1's interface towards R2: "
                "a netem qdisc adds the base RTT and a child tbf qdisc limits the rate to 10 Mbit/s with a "
                "tail-drop queue of k x BDP bytes. Access links are unshaped and TSO/GSO/GRO offloads are "
                "disabled so the qdisc sees real 1514-byte packets.")]
    tc = os.path.join(res, "topology_check.txt")
    if os.path.exists(tc):
        with open(tc) as f:
            txt = f.read()
        m = re.search(r"traceroute to.*?(?=\n-----)", txt, re.S)
        if m:
            story += [P("Measured traceroute h1 -> h3 (from results/topology_check.txt):"),
                      P(esc(m.group(0)).replace("\n", "<br/>"), "code")]

    # 4 Methodology
    story += [P("4. Methodology and metrics", "h1")]
    mt = [["Experiment", "Conditions", "Flows", "Runs performed"]]
    if e1:
        mt.append(["E1 single flow", "RTT %s ms, buffer 1 x BDP" % "/".join("%g" % x for x in sorted(set(r["rtt_ms"] for r in e1))),
                   "Reno, CUBIC, BBR", "%d (%s s)" % (len(e1), "/".join(str(d) for d in sorted(durations.get("E1", []))))])
    if e2:
        mt.append(["E2 buffer study", "buffer %s x BDP at RTT %d ms" % ("/".join("%g" % x for x in sorted(set(r["buf_mult"] for r in e2))), C.E2_RTT_MS),
                   "Reno, CUBIC, BBR", "%d (%s s)" % (len(e2), "/".join(str(d) for d in sorted(durations.get("E2", []))))])
    if e3:
        mt.append(["E3 two competing flows", "RTT %s ms, buffer 1 x BDP" % "/".join("%g" % x for x in sorted(set(r["rtt_ms"] for r in e3))),
                   "CUBIC-CUBIC, CUBIC-BBR, Reno-CUBIC", "%d (%s s)" % (len(e3), "/".join(str(d) for d in sorted(durations.get("E3", []))))])
    for e in ("E1", "E2", "E3"):
        if e not in performed:
            mt.append([e, "-", "-", "not performed"])
    story += [table(mt, [PAGE_W * .2, PAGE_W * .35, PAGE_W * .27, PAGE_W * .18]), Spacer(1, 3)]
    dset = sorted(set(r["duration"] for r in rows))
    if len(dset) > 1:
        common = max(dset, key=lambda d: sum(1 for r in rows if r["duration"] == d))
        odd = [r for r in rows if r["duration"] != common]
        story += [P("<b>Note on flow duration:</b> %d of %d runs lasted %d s; %s lasted %s (they were "
                    "completed during a first, longer attempt and kept). Throughput and queueing delay are "
                    "time averages and stay comparable; retransmissions are therefore reported "
                    "<b>per second</b> (count / duration) instead of as totals."
                    % (len(rows) - len(odd), len(rows), common,
                       ", ".join("%s run %s" % (r["condition"].replace("_buf1.0", "").replace("_", " "), r["run"])
                                 for r in odd),
                       "/".join("%d s" % d for d in sorted(set(r["duration"] for r in odd)))))]
    story += [P("Flows are generated with iperf3 (-C selects the algorithm; the algorithm actually used is "
                "checked in iperf3's JSON). A sampler runs ss -tin every 50 ms on the sender (cwnd, ssthresh, "
                "smoothed RTT) and tc -s qdisc every 50 ms on R1 (queue backlog, drops). <b>Throughput</b> = "
                "iperf3 receiver goodput; <b>utilization</b> = throughput / 10 Mbit/s (header overhead limits "
                "goodput to about 95.6 %); <b>queue delay tc</b> = mean of backlog x 8 / rate; <b>RTT-based "
                "queue</b> = mean of (smoothed RTT - min RTT); <b>retransmissions</b> from iperf3. Values are "
                "mean ± sample standard deviation over the repeated runs.")]

    # 5 Results
    story += [P("5. Results", "h1")]
    if e1:
        rt = sorted(set(r["rtt_ms"] for r in e1))
        story += [P("5.1 E1 - single flow, RTT varied", "h2"), single_table(s1, "rtt_ms", rt, "RTT"),
                  Spacer(1, 4)]
        story += fig(os.path.join(plots, "E1_bars.png"), 17, "Figure 2. E1: throughput, utilization, mean queueing delay and retransmissions (error bars = std).", 5.2)
        o, _ = single_observations(s1, "rtt_ms", rt)
        story += bullets(o)
        tr = os.path.join(plots, "traces", "E1_rtt50.png")
        if not os.path.exists(tr):
            cand = sorted(glob.glob(os.path.join(plots, "traces", "E1_rtt*.png")))
            tr = cand[0] if cand else None
        story += fig(tr, 16, "Figure 3. cwnd and bottleneck queueing delay of run 1 (Reno, CUBIC, BBR from top to bottom).", 9.5)
    if e2:
        bf = sorted(set(r["buf_mult"] for r in e2))
        story += [P("5.2 E2 - buffer size study (RTT %d ms)" % C.E2_RTT_MS, "h2"),
                  single_table(s2, "buf_mult", bf, "Buffer"), Spacer(1, 4)]
        story += fig(os.path.join(plots, "E2_bars.png"), 17, "Figure 4. E2: metrics versus buffer size.", 5.2)
        o, _ = single_observations(s2, "buf_mult", bf)
        story += bullets(o)
    if e3:
        rt3 = sorted(set(r["rtt_ms"] for r in e3))
        story += [P("5.3 E3 - two competing flows, Jain's fairness index", "h2"),
                  pair_table(s3, rt3), Spacer(1, 4)]
        story += fig(os.path.join(plots, "E3_fairness.png"), 17, "Figure 5. E3: Jain's index and per-flow throughput.", 5)
        story += bullets(pair_observations(s3, rt3))

    # 6 Simulator
    story += [P("6. Tahoe/Reno simulator versus the kernel", "h1"),
              P("The round-based simulator (lab/tahoe_reno_sim.py) reproduces the textbook scenario "
                "(ssthresh = 8, triple duplicate ACK in round 8 at cwnd = 12): Reno continues from 9 "
                "(ssthresh 6 + 3) while Tahoe restarts from 1. In bottleneck mode a loss occurs whenever "
                "cwnd exceeds BDP + buffer and each round lasts max(base RTT, cwnd x packet time). The "
                "kernel differs in detail (per-ACK growth, SACK/PRR recovery, slow-start overshoot), so the "
                "comparison is about the shape and range of the sawtooth.")]
    sv = os.path.join(sim, "sim_vs_kernel_rtt50.png")
    story += fig(sv if os.path.exists(sv) else os.path.join(sim, "textbook.png"), 17,
                 "Figure 6. Left: simulator, textbook scenario. Right: kernel Reno cwnd (ss, 50 ms) vs simulated Reno, same RTT and buffer.", 6.5)

    # 7 Packet capture
    story += [P("7. Packet capture analysis", "h1")]
    ca = sorted(glob.glob(os.path.join(caps, "*_analysis.txt")))
    if ca:
        t = [["Capture (.pcapng)", "Data segments", "Retransmissions", "Duplicate ACKs",
              "First retrans. (s)", "RTT min / max (ms)"]]
        for p in ca:
            with open(p) as f:
                d = json.load(f)
            t.append([os.path.basename(d["capture"]), d["data_segments"], d["retransmissions"],
                      d["duplicate_acks"],
                      "-" if d["first_retransmission_s"] is None else "%.2f" % d["first_retransmission_s"],
                      "%s / %s" % (d["rtt_min_ms"], d["rtt_max_ms"])])
        story += [P("Captures were taken with tcpdump on h1-eth0 and analysed with tshark "
                    "(tcp.analysis.retransmission, tcp.analysis.duplicate_ack, tcp.analysis.ack_rtt); "
                    "the files are in captures/ and open in Wireshark. The RTT in the capture is measured "
                    "per ACKed segment at the sender, so values far above base RTT + full buffer belong to "
                    "segments acknowledged only after loss recovery, not to the queue itself."),
                  table(t, [PAGE_W * x for x in (.34, .12, .13, .13, .13, .15)]), Spacer(1, 4)]
        ap = os.path.join(caps, "E1_rtt50_buf1.0_reno_analysis.png")
        if not os.path.exists(ap):
            ap = sorted(glob.glob(os.path.join(caps, "*_analysis.png")))[0]
        story += fig(ap, 13, "Figure 7. Annotated capture: time-sequence graph (slow start, retransmissions), RTT and sending rate.", 10)
    else:
        story += [P("No capture analyses found (run the experiments with --pcap and make_deliverables.sh).")]
    shots_png = sorted(glob.glob(os.path.join(shots, "*.png")) + glob.glob(os.path.join(shots, "*.jpg")))
    ann = [x for x in shots_png if "annotated" in os.path.basename(x)]
    shots_png = ann or shots_png
    for i, sp in enumerate(shots_png[:4]):
        name = re.sub(r"^[0-9]+[ _]", "", os.path.splitext(os.path.basename(sp))[0]).replace("_", " ")
        story += fig(sp, 14, "Figure S%d. Wireshark screenshot: %s." % (i + 1, esc(name)), 8)

    # 8 Discussion
    story += [P("8. Comparison with the expected outcomes", "h1"), expectations(s1, s2, s3), Spacer(1, 4),
              ] + bbr_note(s1, s2) + [
              P("Where a result is not consistent with the expectation we report it as measured. "
                "Possible reasons include the short flow duration, timing noise of a virtual machine and "
                "the specific behaviour of the kernel's BBR v1 and CUBIC implementations.")]

    # 9 Limitations
    lim = ["All nodes run on one virtual machine, so CPU scheduling adds timing noise; links are emulated with tc.",
           "BBR is the kernel's BBR v1; newer versions (BBRv2/v3) react to loss and may behave differently.",
           "Utilization is goodput based, so about 95.6 % already means a full link."]
    if len(durs) > 1:
        lim.insert(0, "Flow durations were not identical across runs (%s); retransmissions are normalised "
                      "per second, but runs of different length contain a different share of slow start."
                   % dur_txt)
    if durs and min(durs) < C.DURATION_S:
        lim.insert(0, "Most flows lasted %d s instead of the %d s planned in the proposal (time constraints); "
                      "fewer congestion cycles per run make the averages noisier." % (min(durs), C.DURATION_S))
    missing = [e for e in ("E1", "E2", "E3") if e not in performed]
    if missing:
        lim.insert(0, "Experiment(s) %s from the proposal were not performed and are left for future work."
                   % ", ".join(missing))
    story += [P("9. Limitations", "h1")] + bullets(lim)

    # 10 Conclusion
    concl = ("We built a reproducible lab in which only tc settings change between runs, and measured "
             "the kernel's Reno, CUBIC and BBR over %d runs. The tables and figures above show how "
             "throughput, queueing delay and retransmissions depend on the algorithm and the RTT%s; section 8 "
             "summarises which of our expectations the measurements confirmed. Everything can be repeated "
             "with the scripts and README in the repository." % (
                 n_runs, ", and on the buffer size" if e2 else "") + (" Competing-flow fairness is quantified with Jain's index." if e3 else ""))
    story += [P("10. Conclusion", "h1"), P(concl)]

    story += [P("AI-use disclosure", "h1"),
              P("Claude (Anthropic) was used to write the lab scripts and documentation and to structure this "
                "report; the generator script fills in all measured values automatically. The measurements were "
                "run by the team on our own VM. Details are in AI_DISCLOSURE.md.")]
    story += [P("References", "h1")]
    story += bullets([
        "J. Kurose and K. Ross, Computer Networking: A Top-Down Approach, 9th ed., Sections 3.5-3.7.",
        "M. Allman, V. Paxson and E. Blanton, TCP Congestion Control, RFC 5681, 2009.",
        "S. Ha, I. Rhee and L. Xu, CUBIC: A New TCP-Friendly High-Speed TCP Variant, ACM SIGOPS OSR, 2008.",
        "N. Cardwell et al., BBR: Congestion-Based Congestion Control, ACM Queue 14(5), 2016.",
        "R. Jain, D. Chiu and W. Hawe, A Quantitative Measure of Fairness..., DEC TR-301, 1984."])

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.drawString(1.8 * cm, 1.1 * cm, "CS3001 Project 10 - TCP Congestion Control Lab")
        canvas.drawRightString(A4[0] - 1.8 * cm, 1.1 * cm, "Page %d" % doc.page)
        canvas.restoreState()

    doc = SimpleDocTemplate(out_pdf, pagesize=A4, leftMargin=1.8 * cm, rightMargin=1.8 * cm,
                            topMargin=1.5 * cm, bottomMargin=1.6 * cm,
                            title=TITLE, author=", ".join(t[0] for t in TEAM))
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return out_pdf, doc.page


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--results", default=os.path.join(ROOT, "results"))
    ap.add_argument("--out", default=os.path.join(ROOT, "Technical_Report.pdf"))
    a = ap.parse_args()
    pdf, pages = build(a.results, a.out)
    print("wrote %s (%d pages)" % (pdf, pages))


if __name__ == "__main__":
    main()
