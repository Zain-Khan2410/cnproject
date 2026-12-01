#!/usr/bin/env python3
"""
selftest.py - checks the parts that do not need Mininet (works on any PC).

    python3 lab/selftest.py

Tests the ss / tc / iperf3 parsers on real-looking output, Jain's index,
the BDP numbers of the proposal and the simulator's textbook sequence.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C  # noqa: E402
import tahoe_reno_sim as S  # noqa: E402
from parsers import (jain_index, parse_iperf_json, parse_ss_output,  # noqa: E402
                     parse_tc_tbf)

SS_TEXT = """Recv-Q Send-Q   Local Address:Port    Peer Address:Port Process
0      0            10.0.1.10:43210      10.0.3.10:5201
\t cubic wscale:7,7 rto:204 rtt:3.817/1.4 ato:40 mss:1448 pmtu:1500 rcvmss:536 advmss:1448 cwnd:10 bytes_sent:189 bytes_acked:190 bytes_received:4 segs_out:8 segs_in:6 data_segs_out:4 send 30.3Mbps lastsnd:52 pacing_rate 60.6Mbps delivery_rate 2.9Mbps delivered:5 app_limited busy:4ms rcv_space:14480 rcv_ssthresh:64088 minrtt:3.7
0      260640       10.0.1.10:43212      10.0.3.10:5201
\t bbr wscale:7,7 rto:256 rtt:55.2/2.1 mss:1448 pmtu:1500 rcvmss:536 advmss:1448 cwnd:96 ssthresh:70 bytes_sent:30000000 bytes_retrans:14480 bytes_acked:29800000 segs_out:20000 bbr:(bw:9.6Mbps,mrtt:50.8,pacing_gain:1,cwnd_gain:2) send 20.1Mbps pacing_rate 9.5Mbps delivery_rate 9.4Mbps delivered:19990 busy:30000ms unacked:60 retrans:0/10 rcv_space:14480 rcv_ssthresh:64088 minrtt:50.6
"""

TC_TEXT = """qdisc netem 1: root refcnt 2 limit 10000 delay 50.0ms
 Sent 75123456 bytes 49620 pkt (dropped 0, overlimits 0 requeues 0)
 backlog 92844b 61p requeues 0
qdisc tbf 10: parent 1:1 rate 10Mbit burst 10000b lat 46.0ms
 Sent 75000000 bytes 49540 pkt (dropped 37, overlimits 9000 requeues 0)
 backlog 61Kb 41p requeues 0
"""

IPERF = {
    "intervals": [{"sum": {"start": 0, "end": 1, "bits_per_second": 9.1e6, "retransmits": 3}}],
    "end": {"sum_sent": {"bits_per_second": 9.6e6, "retransmits": 42, "bytes": 72000000},
            "sum_received": {"bits_per_second": 9.55e6, "bytes": 71600000},
            "sender_tcp_congestion": "cubic"},
}


class Tests(unittest.TestCase):
    def test_ss(self):
        s = parse_ss_output(SS_TEXT)
        self.assertEqual(len(s), 2)
        a, b = s
        self.assertEqual((a["local_port"], a["peer_port"], a["ca"]), (43210, 5201, "cubic"))
        self.assertEqual(a["cwnd"], 10)
        self.assertIsNone(a["ssthresh"])            # rcv_ssthresh must not match
        self.assertAlmostEqual(a["rtt_ms"], 3.817)
        self.assertAlmostEqual(a["minrtt_ms"], 3.7)
        self.assertEqual(b["ca"], "bbr")
        self.assertEqual(b["cwnd"], 96)             # cwnd_gain must not match
        self.assertEqual(b["ssthresh"], 70)
        self.assertAlmostEqual(b["rtt_ms"], 55.2)    # mrtt must not match
        self.assertEqual(b["retrans_total"], 10)
        self.assertEqual(b["bytes_acked"], 29800000)
        self.assertAlmostEqual(b["delivery_rate_bps"], 9.4e6)

    def test_tc(self):
        q = parse_tc_tbf(TC_TEXT)                   # must read tbf, not netem
        self.assertEqual(q["dropped"], 37)
        self.assertEqual(q["backlog_bytes"], 61 * 1024)
        self.assertEqual(q["backlog_pkts"], 41)

    def test_iperf(self):
        r = parse_iperf_json(IPERF)
        self.assertEqual(r["retransmits"], 42)
        self.assertAlmostEqual(r["throughput_bps"], 9.55e6)
        self.assertEqual(r["cc_reported"], "cubic")

    def test_jain(self):
        self.assertAlmostEqual(jain_index([5, 5]), 1.0)
        self.assertAlmostEqual(jain_index([10, 0]), 0.5)
        self.assertAlmostEqual(jain_index([8, 2]), 100 / (2 * 68.0))

    def test_bdp(self):                             # numbers from the proposal
        self.assertEqual(C.bdp_bytes(20), 25000)
        self.assertEqual(C.bdp_bytes(50), 62500)
        self.assertEqual(C.bdp_bytes(100), 125000)
        self.assertEqual(C.buffer_bytes(50, 0.5), 31250)

    def test_textbook_simulator(self):              # Kurose & Ross Fig. 3.53
        tahoe, reno = S.textbook()
        self.assertEqual([r["cwnd"] for r in reno][:12],
                         [1, 2, 4, 8, 9, 10, 11, 12, 9, 10, 11, 12])
        self.assertEqual([r["cwnd"] for r in tahoe][:13],
                         [1, 2, 4, 8, 9, 10, 11, 12, 1, 2, 4, 6, 7])
        self.assertEqual(reno[8]["ssthresh"], 6)

    def test_bottleneck_simulator(self):
        rows, info = S.bottleneck(50, 1.0, 60)
        self.assertTrue(any(r["event"] for r in rows))           # losses happen
        ca = [r["cwnd"] for r in rows if r["time_s"] > 10]
        self.assertLessEqual(max(ca), info["capacity_pkts"] + 1)  # sawtooth stays under
        self.assertGreaterEqual(min(ca), info["capacity_pkts"] / 2 - 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
