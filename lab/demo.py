#!/usr/bin/env python3
"""
demo.py - the live proof-of-concept from section 5 of the proposal.

    sudo python3 lab/demo.py                      # asks which algorithm to use
    sudo python3 lab/demo.py --cc bbr --pair cubic bbr --rtt 50

Steps (press Enter between steps; --no-pause to run straight through):
  1. bring up the topology, show routing tables, ping and traceroute h1 -> h3
  2. 60 s iperf3 flow with the chosen algorithm, cwnd/RTT sampled every 50 ms,
     packets captured on h1 into capture.pcapng
  3. plot cwnd, RTT and queueing delay of that run
  4. two competing flows (default CUBIC vs BBR) and Jain's fairness index
  5. Tahoe/Reno simulator next to a kernel Reno trace
  6. tell you where the .pcapng is for Wireshark
Everything is saved in results/demo/<date_time>/.
"""
import argparse
import os
import sys
import time

from mininet.cli import CLI
from mininet.log import setLogLevel

LAB_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, LAB_DIR)
import config as C  # noqa: E402
import flows as F  # noqa: E402
from compare_sim_kernel import compare  # noqa: E402
from plot_run import plot_run  # noqa: E402
from topology import build_network, show_routing  # noqa: E402


def step(title, pause):
    print("\n" + "=" * 70 + "\n" + title + "\n" + "=" * 70)
    if pause:
        try:
            input("Press Enter to start this step... ")
        except EOFError:
            pass


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cc", choices=C.ALGOS, help="algorithm for the single flow")
    ap.add_argument("--pair", nargs=2, choices=C.ALGOS, default=["cubic", "bbr"])
    ap.add_argument("--rtt", type=int, default=50, choices=C.RTTS_MS)
    ap.add_argument("--buf", type=float, default=1.0)
    ap.add_argument("--duration", type=int, default=C.DURATION_S)
    ap.add_argument("--no-pause", action="store_true")
    ap.add_argument("--cli", action="store_true", help="open the Mininet CLI at the end")
    a = ap.parse_args()
    pause = not a.no_pause

    cc = a.cc
    while cc not in C.ALGOS:
        cc = input("Which algorithm for the single flow? (reno / cubic / bbr): ").strip().lower()

    out = os.path.join(os.path.dirname(LAB_DIR), "results", "demo",
                       time.strftime("%Y%m%d_%H%M%S"))
    os.makedirs(out, exist_ok=True)
    setLogLevel("info")

    step("STEP 1: topology, routing tables, traceroute", pause)
    net = build_network(a.rtt, a.buf)
    setLogLevel("warning")
    try:
        with open(os.path.join(out, "topology_check.txt"), "w") as f:
            f.write(show_routing(net))
        F.start_servers(net)
        bn = {"rtt_ms": a.rtt, "buf_mult": a.buf, "rate_mbit": C.RATE_MBIT,
              "buffer_bytes": C.buffer_bytes(a.rtt, a.buf),
              "bdp_bytes": C.bdp_bytes(a.rtt), "exp": "demo"}

        step("STEP 2: %d s single %s flow h1 -> h3 (sampling cwnd/RTT every 50 ms, "
             "capturing packets)" % (a.duration, cc.upper()), pause)
        fl = dict(C.FLOW1, cc=cc)
        single_dir = os.path.join(out, "single_%s" % cc)
        res = F.run_flows(net, [fl], a.duration, single_dir, dict(bn, condition="single"),
                          pcap=True)
        F.print_result(res)

        step("STEP 3: plot cwnd and queueing delay", pause)
        print("plot saved to", plot_run(single_dir))

        step("STEP 4: two competing flows: %s (h1->h3) vs %s (h2->h4)"
             % (a.pair[0].upper(), a.pair[1].upper()), pause)
        pair_dir = os.path.join(out, "pair_%s_vs_%s" % tuple(a.pair))
        flows = [dict(C.FLOW1, cc=a.pair[0]), dict(C.FLOW2, cc=a.pair[1])]
        res2 = F.run_flows(net, flows, a.duration, pair_dir,
                           dict(bn, condition="pair", pair="%s_vs_%s" % tuple(a.pair)))
        F.print_result(res2)
        print("plot saved to", plot_run(pair_dir))

        step("STEP 5: Tahoe/Reno simulator vs kernel Reno trace", pause)
        if cc == "reno":
            reno_dir = single_dir
        else:
            reno_dir = os.path.join(out, "single_reno")
            print("Running a 30 s kernel Reno flow for the comparison ...")
            F.run_flows(net, [dict(C.FLOW1, cc="reno")], 30, reno_dir,
                        dict(bn, condition="single"))
        print("comparison saved to", compare(reno_dir))

        step("STEP 6: Wireshark", False)
        print("Packet capture: %s" % res.get("pcap"))
        print("Open it in Wireshark and use:\n"
              "  Statistics > TCP Stream Graphs > Time Sequence (tcptrace)  -> slow start,\n"
              "      the sawtooth, retransmissions\n"
              "  display filter  tcp.analysis.retransmission  or  tcp.analysis.duplicate_ack\n"
              "  Statistics > TCP Stream Graphs > Round Trip Time            -> queueing delay\n"
              "  Statistics > I/O Graphs                                      -> throughput")
        print("\nAll demo files are in", out)
        if a.cli:
            CLI(net)
    finally:
        F.stop_servers()
        net.stop()


if __name__ == "__main__":
    if os.geteuid() != 0:
        sys.exit("Run with sudo: sudo python3 lab/demo.py")
    main()
