"""
flows.py - runs one measurement (one or two iperf3 flows) on a running network.

For every run it:
  1. flushes cached TCP metrics on the senders,
  2. starts the tc queue sampler on R1 and one ss sampler per sender,
  3. optionally starts tcpdump on h1 (saved as .pcapng for Wireshark),
  4. starts the iperf3 client(s) with `-C <algorithm> -J` at the same moment,
  5. waits, stops everything and stores the iperf3 JSON + meta.json.

Files written into the run directory:
  meta.json              settings of the run (algorithm, RTT, buffer, times...)
  <flow>_iperf.json      raw iperf3 output
  <flow>_ss.csv          cwnd/RTT samples every 50 ms
  qdisc.csv              bottleneck backlog / drops every 50 ms
  capture.pcapng         only when pcap=True
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import time

LAB_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, LAB_DIR)
import config as C  # noqa: E402
from parsers import jain_index, parse_iperf_json  # noqa: E402

PY = sys.executable or "python3"
_servers = []


def start_servers(net):
    """One iperf3 server per receiver: h3:5201 and h4:5202."""
    for f in (C.FLOW1, C.FLOW2):
        p = net[f["dst"]].popen(["iperf3", "-s", "-p", str(f["port"])],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _servers.append(p)
    time.sleep(1.0)


def stop_servers():
    for p in _servers:
        try:
            p.terminate()
            p.wait(timeout=5)
        except Exception:
            pass
    del _servers[:]


def _stop(p, sig=signal.SIGTERM, timeout=10):
    if p is None or p.poll() is not None:
        return
    try:
        p.send_signal(sig)
        p.wait(timeout=timeout)
    except Exception:
        p.kill()


def run_flows(net, flows, duration, outdir, meta_extra=None, pcap=False):
    """Run the given flows in parallel and return a result dict.

    flows: list of dicts like {"name","src","dst","port","cc"}.
    """
    os.makedirs(outdir, exist_ok=True)
    r1 = net[C.BOTTLENECK_NODE]
    sample_len = duration + 6

    for f in flows:
        net[f["src"]].cmd("ip tcp_metrics flush all >/dev/null 2>&1")

    helpers = []
    helpers.append(r1.popen(
        [PY, os.path.join(LAB_DIR, "qdisc_sampler.py"), "--dev", C.BOTTLENECK_IFACE,
         "--interval", str(C.SAMPLE_INTERVAL_S), "--duration", str(sample_len),
         "--out", os.path.join(outdir, "qdisc.csv")],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    for f in flows:
        helpers.append(net[f["src"]].popen(
            [PY, os.path.join(LAB_DIR, "sampler.py"), "--dst", C.IP[f["dst"]],
             "--dport", str(f["port"]), "--interval", str(C.SAMPLE_INTERVAL_S),
             "--duration", str(sample_len),
             "--out", os.path.join(outdir, "%s_ss.csv" % f["name"])],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))

    tcpdump = None
    pcap_raw = os.path.join(outdir, "capture.pcap")
    if pcap:
        h = net[flows[0]["src"]]
        tcpdump = h.popen(["tcpdump", "-i", "%s-eth0" % flows[0]["src"], "-s", "128",
                           "-Z", "root", "-w", pcap_raw, "tcp"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    time.sleep(1.5)                       # samplers and tcpdump are ready

    t_start = time.time()
    clients = []
    for f in flows:
        clients.append(net[f["src"]].popen(
            ["iperf3", "-c", C.IP[f["dst"]], "-p", str(f["port"]),
             "-t", str(duration), "-C", f["cc"], "-i", "1", "-J"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            universal_newlines=True))
    outputs = []
    for p in clients:
        try:
            out, err = p.communicate(timeout=duration + 60)
        except subprocess.TimeoutExpired:
            p.kill()
            out, err = p.communicate()
        outputs.append((out, err))
    t_end = time.time()

    time.sleep(0.5)
    _stop(tcpdump, signal.SIGINT)
    for p in helpers:
        _stop(p)

    result = {"flows": []}
    for f, (out, err) in zip(flows, outputs):
        with open(os.path.join(outdir, "%s_iperf.json" % f["name"]), "w") as fh:
            fh.write(out or "")
        try:
            r = parse_iperf_json(out)
        except Exception as e:
            raise RuntimeError("iperf3 %s failed: %s %s" % (f["name"], e, err))
        if r["cc_reported"] and r["cc_reported"] != f["cc"]:
            raise RuntimeError("%s asked for %s but kernel used %s"
                               % (f["name"], f["cc"], r["cc_reported"]))
        r.pop("intervals")
        r.update(f)
        result["flows"].append(r)
    result["jain"] = jain_index([fl["throughput_bps"] for fl in result["flows"]])

    if pcap and os.path.exists(pcap_raw):
        result["pcap"] = _to_pcapng(pcap_raw)

    meta = {"t_start": t_start, "t_end": t_end, "duration": duration,
            "flows": flows, "complete": True,
            "results": result}
    meta.update(meta_extra or {})
    with open(os.path.join(outdir, "meta.json"), "w") as fh:
        json.dump(meta, fh, indent=2)
    return result


def _to_pcapng(pcap_path):
    """Convert tcpdump's .pcap to .pcapng with editcap (part of tshark)."""
    target = pcap_path[:-5] + ".pcapng"
    if shutil.which("editcap"):
        rc = subprocess.call(["editcap", "-F", "pcapng", pcap_path, target])
        if rc == 0:
            os.remove(pcap_path)
            return target
    return pcap_path


def print_result(result):
    for fl in result["flows"]:
        print("  %-6s %-6s %s -> %s : %6.2f Mbit/s  retransmits=%d"
              % (fl["name"], fl["cc"], fl["src"], fl["dst"],
                 fl["throughput_bps"] / 1e6, fl["retransmits"]))
    if len(result["flows"]) > 1:
        print("  Jain's fairness index = %.3f" % result["jain"])
