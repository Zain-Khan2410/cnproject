"""
config.py - every fixed number of the lab lives here.

Change values here (not inside the other scripts) so that every experiment
uses exactly the same settings. All values come from the project proposal.
"""

# ---------------------------------------------------------------- addressing
# Subnet A (senders)    10.0.1.0/24
# Subnet B (bottleneck) 10.0.2.0/24
# Subnet C (receivers)  10.0.3.0/24
IP = {
    "h1": "10.0.1.10",
    "h2": "10.0.1.11",
    "r1_a": "10.0.1.1",   # R1 interface in subnet A (gateway of h1, h2)
    "r1_b": "10.0.2.1",   # R1 interface in subnet B (bottleneck link)
    "r2_b": "10.0.2.2",   # R2 interface in subnet B (bottleneck link)
    "r2_c": "10.0.3.1",   # R2 interface in subnet C (gateway of h3, h4)
    "h3": "10.0.3.10",
    "h4": "10.0.3.11",
}
PREFIX = 24

# Flow 1 is h1 -> h3 on port 5201, flow 2 is h2 -> h4 on port 5202.
FLOW1 = {"name": "flow1", "src": "h1", "dst": "h3", "port": 5201}
FLOW2 = {"name": "flow2", "src": "h2", "dst": "h4", "port": 5202}

# ---------------------------------------------------------------- bottleneck
BOTTLENECK_NODE = "r1"
BOTTLENECK_IFACE = "r1-eth1"   # R1 -> R2 direction (the data direction)
RATE_MBIT = 10                 # bottleneck rate (tbf)
TBF_BURST_BYTES = 10000        # token bucket depth: a few packets only
NETEM_LIMIT_PKTS = 10000       # netem delay line must never drop packets

# ---------------------------------------------------------------- experiments
ALGOS = ["reno", "cubic", "bbr"]
RTTS_MS = [20, 50, 100]
BUFFER_MULTS = [0.5, 1.0, 2.0]
E2_RTT_MS = 50
PAIRS = [("cubic", "cubic"), ("cubic", "bbr"), ("reno", "cubic")]
DURATION_S = 60
RUNS = 3
SAMPLE_INTERVAL_S = 0.05       # ss / tc sampling period (50 ms)
PAUSE_BETWEEN_RUNS_S = 3       # let the queue drain between runs


def bdp_bytes(rtt_ms, rate_mbit=RATE_MBIT):
    """Bandwidth-delay product in bytes.

    10 Mbit/s x 20 ms  = 25 000 B   (25 KB)
    10 Mbit/s x 50 ms  = 62 500 B   (62.5 KB)
    10 Mbit/s x 100 ms = 125 000 B  (125 KB)
    """
    return rate_mbit * 1e6 * (rtt_ms / 1000.0) / 8.0


def buffer_bytes(rtt_ms, mult, rate_mbit=RATE_MBIT):
    """Bottleneck queue size in bytes = mult x BDP."""
    return int(round(mult * bdp_bytes(rtt_ms, rate_mbit)))
