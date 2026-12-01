#!/usr/bin/env python3
"""
topology.py - the routed dumbbell network of the proposal.

    h1, h2 --- [Subnet A] --- R1 ==== [Subnet B: bottleneck] ==== R2 --- [Subnet C] --- h3, h4
             10.0.1.0/24          10.0.2.0/24                       10.0.3.0/24

  * R1 and R2 are ordinary Linux hosts with IP forwarding switched on.
  * s1 and s2 are plain learning switches (OVSBridge, no controller needed).
  * Routing is static: R1 knows 10.0.3.0/24 via 10.0.2.2, R2 knows 10.0.1.0/24
    via 10.0.2.1, and the end hosts use their router as default gateway.
  * The bottleneck is built ONLY with tc on R1's interface towards R2:
        root  netem  -> adds the propagation delay (= base RTT)
        child tbf    -> limits the rate to 10 Mbit/s, queue = k x BDP bytes
    All other links are unshaped (fast), so only the bottleneck limits flows.

Run on its own to get a Mininet CLI with everything configured:

    sudo python3 lab/topology.py --rtt 50 --buf 1.0
"""
import argparse
import os
import subprocess
import sys

from mininet.cli import CLI
from mininet.log import info, setLogLevel
from mininet.net import Mininet
from mininet.node import Node, OVSBridge
from mininet.topo import Topo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C  # noqa: E402


class LinuxRouter(Node):
    """A Mininet node that forwards IPv4 packets (a software router)."""

    def config(self, **params):
        super(LinuxRouter, self).config(**params)
        self.cmd("sysctl -w net.ipv4.ip_forward=1")

    def terminate(self):
        self.cmd("sysctl -w net.ipv4.ip_forward=0")
        super(LinuxRouter, self).terminate()


class DumbbellTopo(Topo):
    def build(self):
        p = "/%d" % C.PREFIX
        s1 = self.addSwitch("s1")
        s2 = self.addSwitch("s2")
        r1 = self.addNode("r1", cls=LinuxRouter, ip=C.IP["r1_a"] + p)
        r2 = self.addNode("r2", cls=LinuxRouter, ip=C.IP["r2_c"] + p)

        # Router LAN interfaces (eth0) and the bottleneck link (eth1)
        self.addLink(s1, r1, intfName2="r1-eth0", params2={"ip": C.IP["r1_a"] + p})
        self.addLink(s2, r2, intfName2="r2-eth0", params2={"ip": C.IP["r2_c"] + p})
        self.addLink(r1, r2, intfName1="r1-eth1", intfName2="r2-eth1",
                     params1={"ip": C.IP["r1_b"] + p},
                     params2={"ip": C.IP["r2_b"] + p})

        # End hosts with their default gateway
        for h, gw, sw in (("h1", "r1_a", s1), ("h2", "r1_a", s1),
                          ("h3", "r2_c", s2), ("h4", "r2_c", s2)):
            node = self.addHost(h, ip=C.IP[h] + p, defaultRoute="via " + C.IP[gw])
            self.addLink(node, sw)


def _root(cmd):
    return subprocess.run(cmd, shell=True, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, universal_newlines=True).stdout


def load_cc_modules():
    """Make sure reno, cubic and bbr are all available in the kernel."""
    _root("modprobe tcp_bbr")
    avail = _root("sysctl -n net.ipv4.tcp_available_congestion_control").split()
    missing = [a for a in C.ALGOS if a not in avail]
    if missing:
        raise RuntimeError("Kernel does not offer %s (available: %s). "
                           "Run: sudo modprobe tcp_bbr" % (missing, avail))
    info("*** Congestion control algorithms available: %s\n" % " ".join(avail))


def disable_offloads(net):
    """Turn off TSO/GSO/GRO so tc sees real 1514-byte packets, not 64 KB
    super-packets (otherwise tbf drops them and results are wrong)."""
    for node in net.hosts:
        for intf in node.intfList():
            if intf.name != "lo":
                node.cmd("ethtool -K %s tso off gso off gro off >/dev/null 2>&1" % intf.name)
    for sw in net.switches:
        for intf in sw.intfList():
            if intf.name != "lo":
                _root("ethtool -K %s tso off gso off gro off >/dev/null 2>&1" % intf.name)


def tune_tcp(net):
    """Per-namespace TCP settings that make runs repeatable."""
    for node in net.hosts:
        # do not reuse ssthresh/RTT learned in a previous run
        node.cmd("sysctl -w net.ipv4.tcp_no_metrics_save=1 >/dev/null")
        # ECN is not part of the main experiments
        node.cmd("sysctl -w net.ipv4.tcp_ecn=0 >/dev/null")


def add_static_routes(net):
    r1, r2 = net["r1"], net["r2"]
    r1.cmd("ip route add 10.0.3.0/24 via %s dev r1-eth1" % C.IP["r2_b"])
    r2.cmd("ip route add 10.0.1.0/24 via %s dev r2-eth1" % C.IP["r1_b"])


def set_bottleneck(net, rtt_ms, buf_mult, rate_mbit=C.RATE_MBIT):
    """(Re)build the bottleneck qdisc on R1: netem delay + tbf rate/queue."""
    r1 = net[C.BOTTLENECK_NODE]
    dev = C.BOTTLENECK_IFACE
    limit = C.buffer_bytes(rtt_ms, buf_mult, rate_mbit)
    r1.cmd("tc qdisc del dev %s root >/dev/null 2>&1" % dev)
    cmds = [
        "tc qdisc add dev %s root handle 1: netem delay %dms limit %d"
        % (dev, rtt_ms, C.NETEM_LIMIT_PKTS),
        "tc qdisc add dev %s parent 1:1 handle 10: tbf rate %dmbit burst %d limit %d"
        % (dev, rate_mbit, C.TBF_BURST_BYTES, limit),
    ]
    for c in cmds:
        out = r1.cmd(c).strip()
        if out:
            raise RuntimeError("tc failed: %s\n%s" % (c, out))
    info("*** Bottleneck %s: %d Mbit/s, base RTT %d ms, buffer %.1f x BDP = %d bytes\n"
         % (dev, rate_mbit, rtt_ms, buf_mult, limit))
    return {"rtt_ms": rtt_ms, "buf_mult": buf_mult, "buffer_bytes": limit,
            "bdp_bytes": C.bdp_bytes(rtt_ms, rate_mbit), "rate_mbit": rate_mbit}


def build_network(rtt_ms=50, buf_mult=1.0):
    load_cc_modules()
    net = Mininet(topo=DumbbellTopo(), switch=OVSBridge, controller=None,
                  autoSetMacs=True)
    net.start()
    add_static_routes(net)
    disable_offloads(net)
    tune_tcp(net)
    set_bottleneck(net, rtt_ms, buf_mult)
    return net


def show_routing(net):
    """Print routing tables of every node plus a traceroute h1 -> h3."""
    out = []
    for name in ("h1", "r1", "r2", "h3"):
        out.append("----- routing table of %s -----" % name)
        out.append(net[name].cmd("ip route").rstrip())
    out.append("----- ping h1 -> h3 (RTT should be about the netem delay) -----")
    out.append(net["h1"].cmd("ping -c 3 -i 0.3 %s" % C.IP["h3"]).rstrip())
    out.append("----- traceroute h1 -> h3 -----")
    tr = net["h1"].cmd("traceroute -n -q 1 -w 2 %s 2>&1" % C.IP["h3"])
    if "not found" in tr or not tr.strip():
        tr = net["h1"].cmd("tracepath -n %s" % C.IP["h3"])
    out.append(tr.rstrip())
    out.append("----- bottleneck qdisc on r1-eth1 -----")
    out.append(net["r1"].cmd("tc qdisc show dev %s" % C.BOTTLENECK_IFACE).rstrip())
    text = "\n".join(out) + "\n"
    print(text)
    return text


def main():
    ap = argparse.ArgumentParser(description="Bring up the dumbbell and open the CLI")
    ap.add_argument("--rtt", type=int, default=50, help="base RTT in ms")
    ap.add_argument("--buf", type=float, default=1.0, help="buffer as a multiple of BDP")
    ap.add_argument("--no-cli", action="store_true", help="only print routes and exit")
    a = ap.parse_args()
    setLogLevel("info")
    net = build_network(a.rtt, a.buf)
    try:
        show_routing(net)
        if not a.no_cli:
            CLI(net)
    finally:
        net.stop()


if __name__ == "__main__":
    if os.geteuid() != 0:
        sys.exit("Run with sudo: sudo python3 lab/topology.py")
    main()
