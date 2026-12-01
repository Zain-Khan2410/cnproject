#!/usr/bin/env python3
"""
run_experiments.py - the fixed script that runs every condition of the proposal.

  E1  single flow, reno / cubic / bbr, RTT 20/50/100 ms, buffer 1 x BDP
  E2  single flow, reno / cubic / bbr, RTT 50 ms, buffer 0.5 / 1 / 2 x BDP
  E3  two flows (cubic-cubic, cubic-bbr, reno-cubic), RTT 20/50/100 ms, 1 x BDP

Each condition is repeated --runs times (3) with --duration second flows (60).
Results go to results/<E>/<condition>_run<k>/ ; a run that already finished
is skipped, so if the VM crashes just start the same command again.

Examples
    sudo python3 lab/run_experiments.py                  # everything (~95 min)
    sudo python3 lab/run_experiments.py --exp E1         # only E1
    sudo python3 lab/run_experiments.py --quick          # 10 s x 1 run smoke test
"""
import argparse
import json
import os
import sys
import time

from mininet.log import setLogLevel

LAB_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, LAB_DIR)
import config as C  # noqa: E402
import flows as F  # noqa: E402
from topology import build_network, set_bottleneck, show_routing  # noqa: E402


def plan(exps, runs):
    """List of (exp, cond_name, rtt, buf, [algos], run) in execution order."""
    jobs = []
    if "E1" in exps:
        for rtt in C.RTTS_MS:
            for cc in C.ALGOS:
                for k in range(1, runs + 1):
                    jobs.append(("E1", "rtt%d_buf1.0_%s" % (rtt, cc), rtt, 1.0, [cc], k))
    if "E2" in exps:
        for buf in C.BUFFER_MULTS:
            for cc in C.ALGOS:
                for k in range(1, runs + 1):
                    jobs.append(("E2", "rtt%d_buf%.1f_%s" % (C.E2_RTT_MS, buf, cc),
                                 C.E2_RTT_MS, buf, [cc], k))
    if "E3" in exps:
        for rtt in C.RTTS_MS:
            for a, b in C.PAIRS:
                for k in range(1, runs + 1):
                    jobs.append(("E3", "rtt%d_buf1.0_%s_vs_%s" % (rtt, a, b),
                                 rtt, 1.0, [a, b], k))
    return jobs


def is_done(run_dir):
    try:
        with open(os.path.join(run_dir, "meta.json")) as f:
            return json.load(f).get("complete", False)
    except (OSError, ValueError):
        return False


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exp", nargs="+", default=["E1", "E2", "E3"],
                    choices=["E1", "E2", "E3"])
    ap.add_argument("--runs", type=int, default=C.RUNS)
    ap.add_argument("--duration", type=int, default=C.DURATION_S)
    ap.add_argument("--out", default=os.path.join(os.path.dirname(LAB_DIR), "results"))
    ap.add_argument("--pcap", action="store_true",
                    help="also save a packet capture for run 1 of every condition")
    ap.add_argument("--quick", action="store_true",
                    help="smoke test: 1 run of 10 s per condition")
    a = ap.parse_args()
    if a.quick:
        a.runs, a.duration = 1, 10
        a.out = a.out.rstrip("/\\") + "_quick"

    jobs = plan(a.exp, a.runs)
    todo = [j for j in jobs if not is_done(os.path.join(a.out, j[0], "%s_run%d" % (j[1], j[5])))]
    est = len(todo) * (a.duration + 5 + C.PAUSE_BETWEEN_RUNS_S) / 60.0
    print("%d runs planned, %d still to do, about %.0f minutes" % (len(jobs), len(todo), est))

    setLogLevel("warning")
    net = build_network()
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "topology_check.txt"), "w") as f:
        f.write(show_routing(net))
    F.start_servers(net)
    current = None
    try:
        for i, (exp, cond, rtt, buf, algos, k) in enumerate(jobs, 1):
            run_dir = os.path.join(a.out, exp, "%s_run%d" % (cond, k))
            if is_done(run_dir):
                continue
            if current != (rtt, buf):
                bn = set_bottleneck(net, rtt, buf)
                current = (rtt, buf)
            flows = []
            for spec, cc in zip((C.FLOW1, C.FLOW2), algos):
                fl = dict(spec)
                fl["cc"] = cc
                flows.append(fl)
            meta = {"exp": exp, "condition": cond, "run": k, "algos": algos,
                    "pair": "_vs_".join(algos) if len(algos) > 1 else None}
            meta.update(bn)
            print("[%d/%d] %s %s run %d" % (i, len(jobs), exp, cond, k))
            res = F.run_flows(net, flows, a.duration, run_dir, meta,
                              pcap=(a.pcap and k == 1))
            F.print_result(res)
            time.sleep(C.PAUSE_BETWEEN_RUNS_S)
    finally:
        F.stop_servers()
        net.stop()
    print("Done. Now run:  python3 lab/analyze.py --results %s" % a.out)


if __name__ == "__main__":
    if os.geteuid() != 0:
        sys.exit("Run with sudo: sudo python3 lab/run_experiments.py")
    main()
