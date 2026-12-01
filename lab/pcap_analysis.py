#!/usr/bin/env python3
"""
pcap_analysis.py - annotated evidence from a .pcapng capture (needs tshark).

    python3 lab/pcap_analysis.py results/E1/rtt50_buf1.0_reno_run1/capture.pcapng

It finds the iperf3 data stream (the TCP stream h1 -> receiver with the most
bytes), then draws three annotated panels, like Wireshark's TCP stream graphs:

  1. time-sequence graph (tcptrace style): data sent vs time, ACKed data,
     retransmissions marked in red, triple-duplicate-ACK events, slow start
  2. RTT measured from the capture (tcp.analysis.ack_rtt) vs the base RTT
  3. throughput in 0.5 s bins

and writes <capture>_analysis.png plus <capture>_analysis.txt with counts.
"""
import argparse
import json
import os
import subprocess
import sys

FIELDS = ["frame.number", "frame.time_relative", "ip.src", "ip.dst", "tcp.srcport",
          "tcp.dstport", "tcp.stream", "tcp.seq", "tcp.len", "tcp.ack",
          "tcp.analysis.ack_rtt"]


def tshark_rows(pcap, display_filter=None):
    cmd = ["tshark", "-r", pcap, "-n", "-T", "fields", "-E", "separator=\t"]
    if display_filter:
        cmd += ["-Y", display_filter]
    for f in FIELDS:
        cmd += ["-e", f]
    out = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         universal_newlines=True, check=True).stdout
    return parse_rows(out)


def parse_rows(text):
    rows = []
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) < len(FIELDS):
            parts += [""] * (len(FIELDS) - len(parts))
        r = dict(zip(FIELDS, parts))
        try:
            rows.append({
                "no": int(r["frame.number"]),
                "t": float(r["frame.time_relative"]),
                "src": r["ip.src"], "dst": r["ip.dst"],
                "sport": int(r["tcp.srcport"] or 0), "dport": int(r["tcp.dstport"] or 0),
                "stream": int(r["tcp.stream"] or -1),
                "seq": int(r["tcp.seq"] or 0), "len": int(r["tcp.len"] or 0),
                "ack": int(r["tcp.ack"] or 0),
                "ack_rtt": float(r["tcp.analysis.ack_rtt"].split(",")[0])
                if r["tcp.analysis.ack_rtt"] else None,
            })
        except ValueError:
            continue
    return rows


def pick_data_stream(rows):
    """The iperf3 data connection is the stream that carries the most bytes."""
    totals = {}
    for r in rows:
        if r["len"] > 0:
            totals[r["stream"]] = totals.get(r["stream"], 0) + r["len"]
    if not totals:
        raise RuntimeError("no TCP payload found in capture")
    return max(totals, key=totals.get)


def analyse(pcap, base_rtt_ms=None, out_png=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    rows = tshark_rows(pcap)
    stream = pick_data_stream(rows)
    s = [r for r in rows if r["stream"] == stream]
    data = [r for r in s if r["len"] > 0]
    sender = data[0]["src"]
    acks = [r for r in s if r["src"] != sender]
    f = "tcp.stream == %d" % stream
    retrans = {r["no"] for r in tshark_rows(pcap, f + " && tcp.analysis.retransmission")}
    fast_re = {r["no"] for r in tshark_rows(pcap, f + " && tcp.analysis.fast_retransmission")}
    dupacks = tshark_rows(pcap, f + " && tcp.analysis.duplicate_ack")
    t0 = data[0]["t"]

    first_loss_t = None
    for r in data:
        if r["no"] in retrans:
            first_loss_t = r["t"] - t0
            break

    fig, ax = plt.subplots(3, 1, figsize=(11, 11), sharex=True)
    a = ax[0]
    a.plot([r["t"] - t0 for r in data if r["no"] not in retrans],
           [(r["seq"] + r["len"]) / 1e6 for r in data if r["no"] not in retrans],
           ".", ms=1, color="#1f77b4", label="data segments sent by %s" % sender)
    a.plot([r["t"] - t0 for r in acks], [r["ack"] / 1e6 for r in acks],
           "-", lw=0.8, color="#2ca02c", label="cumulative ACK from receiver")
    rx = [r for r in data if r["no"] in retrans]
    a.plot([r["t"] - t0 for r in rx], [(r["seq"] + r["len"]) / 1e6 for r in rx],
           "x", ms=5, color="#d62728", label="retransmissions (%d)" % len(rx))
    if first_loss_t:
        end_ss = [r for r in data if r["t"] - t0 <= first_loss_t]
        a.axvspan(0, first_loss_t, color="#ffdd88", alpha=0.35)
        a.annotate("slow start: sending rate doubles every RTT\nuntil the queue overflows",
                   xy=(first_loss_t * 0.5, end_ss[len(end_ss) // 2]["seq"] / 1e6),
                   xytext=(0.04, 0.88), textcoords="axes fraction",
                   arrowprops=dict(arrowstyle="->"), fontsize=9)
        a.annotate("first retransmission: a packet was\ndropped at the full bottleneck queue",
                   xy=(first_loss_t, rx[0]["seq"] / 1e6),
                   xytext=(0.30, 0.62), textcoords="axes fraction",
                   arrowprops=dict(arrowstyle="->", color="#d62728"), fontsize=9,
                   color="#d62728")
    a.set_ylabel("sequence number (MB)")
    a.set_title("Time-sequence graph (tcptrace style), TCP stream %d" % stream)
    a.legend(fontsize=8, loc="lower right")

    rtt = [(r["t"] - t0, r["ack_rtt"] * 1000) for r in acks if r["ack_rtt"] is not None]
    ax[1].plot([x for x, _ in rtt], [y for _, y in rtt], ".", ms=1.5, color="#9467bd",
               label="RTT of each ACKed segment (tcp.analysis.ack_rtt)")
    if base_rtt_ms:
        ax[1].axhline(base_rtt_ms, color="k", ls=":", label="base RTT %g ms (netem)" % base_rtt_ms)
        if rtt:
            peak = max(rtt, key=lambda p: p[1])
            ax[1].annotate("queueing delay = RTT - base RTT\n(here up to %.0f ms)" % (peak[1] - base_rtt_ms),
                           xy=peak, xytext=(0.55, 0.85), textcoords="axes fraction",
                           arrowprops=dict(arrowstyle="->"), fontsize=9)
    ax[1].set_ylabel("RTT (ms)")
    ax[1].legend(fontsize=8, loc="lower right")

    bin_s = 0.5
    end = data[-1]["t"] - t0
    nb = int(end / bin_s) + 1
    tput = [0.0] * nb
    for r in data:
        tput[int((r["t"] - t0) / bin_s)] += r["len"]
    ax[2].step([i * bin_s for i in range(nb)], [b * 8 / bin_s / 1e6 for b in tput],
               where="post", color="#ff7f0e", label="sending rate (payload, 0.5 s bins)")
    ax[2].axhline(10, color="k", ls=":", label="bottleneck 10 Mbit/s")
    ax[2].set_ylabel("Mbit/s")
    ax[2].set_xlabel("time since first data segment (s)")
    ax[2].legend(fontsize=8, loc="lower right")
    for x in ax:
        x.grid(alpha=0.3)
    parts = os.path.abspath(pcap).replace("\\", "/").split("/")
    fig.suptitle("/".join(parts[-3:]))
    fig.tight_layout()
    base = os.path.splitext(pcap)[0]
    out_png = out_png or base + "_analysis.png"
    fig.savefig(out_png, dpi=120)
    plt.close(fig)

    summary = {
        "capture": pcap, "data_stream": stream, "sender": sender,
        "data_segments": len(data), "acks": len(acks),
        "retransmissions": len(retrans), "fast_retransmissions": len(fast_re),
        "duplicate_acks": len(dupacks),
        "first_retransmission_s": first_loss_t,
        "payload_MB": round(sum(r["len"] for r in data) / 1e6, 2),
        "rtt_min_ms": round(min(y for _, y in rtt), 2) if rtt else None,
        "rtt_max_ms": round(max(y for _, y in rtt), 2) if rtt else None,
    }
    with open(base + "_analysis.txt", "w") as fh:
        json.dump(summary, fh, indent=2)
    return out_png, summary


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pcap")
    ap.add_argument("--base-rtt", type=float,
                    help="base RTT in ms (read from meta.json next to the pcap if omitted)")
    a = ap.parse_args()
    base = a.base_rtt
    meta = os.path.join(os.path.dirname(os.path.abspath(a.pcap)), "meta.json")
    if base is None and os.path.exists(meta):
        with open(meta) as fh:
            base = json.load(fh).get("rtt_ms")
    png, summary = analyse(a.pcap, base)
    print(json.dumps(summary, indent=2))
    print("wrote", png)


if __name__ == "__main__":
    sys.exit(main())
