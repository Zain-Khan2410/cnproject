# TCP Congestion Control Lab: Reno, CUBIC and BBR under Controlled Bottlenecks

**CS3001 Computer Networks · FAST-NUCES Karachi · Fall 2026 · Project No. 10**

| Member | Roll No. | Responsibilities |
|---|---|---|
| Muhammad Zain Khan | 24K-0838 | Topology, routers, static routing, tc bottleneck, E1/E2 automation |
| Muhammad Atta Hussain | 24K-0797 | iperf3 flows, cwnd/RTT sampler, competition tests, Jain's index |
| Muhammad Zamin | 24K-0982 | Tahoe/Reno simulator, packet captures, Wireshark analysis, plots, report |

Every TCP sender has to decide how fast to send without knowing the network's capacity.
**Reno** and **CUBIC** treat packet loss as the congestion signal and keep pushing until the
router queue overflows. **BBR** estimates the bottleneck bandwidth and the minimum RTT and
tries to keep the queue short. This project builds a repeatable Linux lab and **measures**
how the real kernel implementations behave, instead of only reading about them.

---

## Contents

- [Deliverables](#deliverables)
- [Network architecture](#network-architecture)
- [How it works](#how-it-works)
- [Results](#results)
- [Running it yourself](#running-it-yourself)
- [Repository layout](#repository-layout)
- [AI-use disclosure](#ai-use-disclosure)
- [References](#references)

---

## Deliverables

| # | Deliverable | Where |
|---|---|---|
| 1 | Project proposal (PDF) | [`CN Project Proposal.pdf`](CN%20Project%20Proposal.pdf) |
| 2 | Architecture diagram + addressing plan | [`ARCHITECTURE.md`](ARCHITECTURE.md) |
| 3 | Packet capture evidence | [`captures/`](captures/) (`.pcapng` + annotated analysis graphs), [`screenshots/`](screenshots/) |
| 4 | Experimental evaluation (3 conditions × 3 algorithms × 3 runs) | [`results/`](results/), [`figures/`](figures/) |
| 5 | Technical report + README | [`Technical_Report.pdf`](Technical_Report.pdf), this file |
| 6 | AI-use disclosure | [`AI_DISCLOSURE.md`](AI_DISCLOSURE.md) |
| 7 | Working POC (live demo) | `sudo python3 lab/demo.py` |

A full explanation of the theory and of every script is in
[`PROJECT_EXPLANATION.md`](PROJECT_EXPLANATION.md), and a step-by-step setup guide is in
[`RUN_GUIDE.md`](RUN_GUIDE.md).

---

## Network architecture

A routed **dumbbell** topology in Mininet: two Linux routers, three subnets, static routing.

```
 h1 10.0.1.10 ─┐                                                           ┌─ h3 10.0.3.10  (iperf3 :5201)
               ├─ s1 ── [ R1 ] ══════ 10 Mbit/s bottleneck ══════ [ R2 ] ── s2 ─┤
 h2 10.0.1.11 ─┘      10.0.1.1 | 10.0.2.1              10.0.2.2 | 10.0.3.1      └─ h4 10.0.3.11  (iperf3 :5202)
 \____ Subnet A 10.0.1.0/24 ____/ \_____ Subnet B 10.0.2.0/24 _____/ \____ Subnet C 10.0.3.0/24 ____/
```

| Subnet | Network | Devices and addresses |
|---|---|---|
| A (senders) | 10.0.1.0/24 | h1 10.0.1.10, h2 10.0.1.11, R1 10.0.1.1 (gateway) |
| B (bottleneck) | 10.0.2.0/24 | R1 10.0.2.1, R2 10.0.2.2 |
| C (receivers) | 10.0.3.0/24 | h3 10.0.3.10, h4 10.0.3.11, R2 10.0.3.1 (gateway) |

- **Flows:** h1 → h3 (TCP 5201) and h2 → h4 (TCP 5202).
- **Routing:** R1 reaches 10.0.3.0/24 via 10.0.2.2, and R2 reaches 10.0.1.0/24 via 10.0.2.1.
  The measured traceroute h1 → h3 is `10.0.1.1 → 10.0.2.2 → 10.0.3.10`.
- **Bottleneck** on R1's interface towards R2, built only with `tc`:
  ```
  tc qdisc add dev r1-eth1 root handle 1: netem delay <RTT>ms limit 10000
  tc qdisc add dev r1-eth1 parent 1:1 handle 10: tbf rate 10mbit burst 10000 limit <k × BDP bytes>
  ```
  `netem` adds the propagation delay and `tbf` is the 10 Mbit/s link with a tail-drop queue.

Full details (devices, routing tables, ports, measurement points) are in [ARCHITECTURE.md](ARCHITECTURE.md).

---

## How it works

```
run_experiments.py ──► topology.py      build network, routes, offloads off, tc bottleneck
                   └─► flows.py         for every run:
                         ├─ sampler.py        (on h1)  ss -tin every 50 ms → cwnd, RTT, retrans
                         ├─ qdisc_sampler.py  (on R1)  tc -s qdisc every 50 ms → queue, drops
                         ├─ tcpdump           (on h1)  → capture.pcapng
                         └─ iperf3 -c ... -C reno|cubic|bbr -J
analyze.py         ──► mean ± std tables, bar charts, cwnd/queue traces
pcap_analysis.py   ──► annotated time-sequence / RTT / throughput graphs from the captures (tshark)
tahoe_reno_sim.py  ──► Tahoe/Reno simulator (textbook figure + bottleneck mode)
make_report.py     ──► Technical_Report.pdf, generated from the measured data
demo.py            ──► the live proof of concept
```

**Metrics**

| Metric | How it is measured |
|---|---|
| Throughput | iperf3 receiver goodput |
| Link utilization | throughput / 10 Mbit/s (header overhead caps goodput at about 95.6 %) |
| Queueing delay | tc backlog × 8 / rate at R1, sampled every 50 ms (and RTT − min RTT from `ss`) |
| cwnd over time | `ss -tin` every 50 ms |
| Retransmissions | iperf3 sender count (reported per second in the report) |
| Fairness | Jain's index J = (Σx)² / (n·Σx²) |

The bandwidth-delay product (BDP) at 10 Mbit/s is 25 KB at 20 ms, 62.5 KB at 50 ms and 125 KB at 100 ms.

---

## Results

**Experiment E1:** a single flow of each algorithm at **RTT 20 / 50 / 100 ms** with a
**1 × BDP buffer**, 3 runs per condition (27 runs). Values are mean ± standard deviation.

| RTT | Algorithm | Throughput (Mbit/s) | Utilization (%) | Mean queueing delay (ms) |
|---|---|---|---|---|
| 20 ms | Reno | 7.41 ± 0.41 | 74.1 ± 4.1 | 5.75 ± 0.46 |
| 20 ms | CUBIC | 7.44 ± 0.17 | 74.4 ± 1.7 | 5.56 ± 0.53 |
| 20 ms | BBR | 7.24 ± 0.88 | 72.4 ± 8.8 | 7.86 ± 1.90 |
| 50 ms | Reno | 7.73 ± 0.45 | 77.3 ± 4.5 | 15.82 ± 4.26 |
| 50 ms | CUBIC | 7.85 ± 0.17 | 78.5 ± 1.8 | 13.56 ± 1.79 |
| 50 ms | BBR | 7.90 ± 1.15 | 79.0 ± 11.5 | 23.21 ± 6.41 |
| 100 ms | Reno | 6.84 ± 0.16 | 68.4 ± 1.6 | 20.27 ± 6.75 |
| 100 ms | CUBIC | 7.47 ± 0.04 | 74.7 ± 0.4 | 26.93 ± 4.05 |
| 100 ms | BBR | 8.76 ± 0.58 | 87.6 ± 5.9 | 32.10 ± 16.02 |

Full tables, including p95 delay, retransmissions and drops, are in
[`results/summary_E1.md`](results/summary_E1.md). Every run's raw data is in
[`results/E1/`](results/E1/).

![E1 results](figures/E1_bars.png)

**cwnd and bottleneck queue at RTT 50 ms:** the Reno and CUBIC sawtooth next to BBR's flat
window with its ProbeRTT dip:

![cwnd traces](figures/E1_rtt50.png)

**What we observed**

- **Reno and CUBIC** show the classic sawtooth. cwnd grows until the buffer overflows, then
  drops (to ½ for Reno, to 0.7 for CUBIC), and the queue drains after each loss.
- **CUBIC beats Reno at high RTT.** At 100 ms CUBIC reached 7.47 Mbit/s against Reno's
  6.84 Mbit/s, because CUBIC's growth depends on time, not on the number of RTTs.
- **BBR had the highest throughput at 100 ms** (8.76 Mbit/s) but **not the shortest queue**.
  BBR v1 keeps up to 2 × BDP in flight, so with only a 1 × BDP buffer it keeps a standing queue.
  The queue empties only during ProbeRTT (the dip in BBR's cwnd about every 10 s). This
  differs from the textbook expectation, and the report explains why.
- At 20 ms BBR had the highest retransmission rate, which shows that it ignores loss.

**Packet captures:** annotated graphs made from the `.pcapng` files show slow start, the
retransmissions and RTT growth:

![capture analysis](figures/E1_rtt50_buf1.0_reno_analysis.png)

**Simulator:** our Tahoe/Reno simulator reproduces the textbook figure (Kurose & Ross,
Fig. 3.53), shown next to the real kernel Reno trace:

![simulator](figures/sim_vs_kernel_rtt50.png)

> **Scope note.** Because of time limits, E1 used 15 s flows; 2 runs from an earlier
> attempt used 60 s. The buffer-size study (E2) and two-flow fairness tests (E3) from the
> proposal were not run as full experiments. The scripts support them, and the live demo
> shows two competing flows with Jain's index. All of this is stated in the
> [technical report](Technical_Report.pdf).

---

## Running it yourself

**Requirements:** Ubuntu 24.04 (or 22.04/20.04) in VirtualBox with 2 CPUs and 4 GB RAM.
The setup script installs Mininet, Open vSwitch, iperf3, tcpdump, tshark, NumPy, Matplotlib
and ReportLab.

```bash
bash setup_vm.sh                                   # install + self-tests
sudo python3 lab/topology.py --no-cli              # routing tables, ping, traceroute
sudo python3 lab/run_experiments.py --pcap         # E1 + E2 + E3, 3 runs × 60 s (~95 min)
#   faster: sudo python3 lab/run_experiments.py --exp E1 --duration 15 --pcap   (~10 min)
bash make_deliverables.sh                          # tables, graphs, capture analysis, report PDF
sudo python3 lab/demo.py                           # live demo
```

If a run is interrupted, run `sudo mn -c` and start the same command again: completed runs
are skipped. See [RUN_GUIDE.md](RUN_GUIDE.md) for expected output at each step and fixes
for common errors.

**Live demo (`lab/demo.py`)**
1. Brings up the topology and shows the routing tables, ping and traceroute.
2. Runs a flow with Reno, CUBIC or BBR (chosen on the spot) while sampling cwnd/RTT every 50 ms.
3. Plots cwnd and queueing delay.
4. Runs two competing flows (CUBIC vs BBR) and prints Jain's fairness index.
5. Shows the Tahoe/Reno simulator next to a kernel Reno trace.
6. Saves a `.pcapng` for Wireshark.

---

## Repository layout

```
├── CN Project Proposal.pdf     proposal
├── Technical_Report.pdf        technical report (generated from the measurements)
├── ARCHITECTURE.md             topology, subnets, IPs, ports, devices, flows
├── PROJECT_EXPLANATION.md      theory + every script explained + viva Q&A
├── RUN_GUIDE.md                step-by-step setup and run guide
├── AI_DISCLOSURE.md            AI-use disclosure
├── setup_vm.sh                 installs everything on Ubuntu
├── make_deliverables.sh        builds tables, figures, capture analysis and report
├── lab/
│   ├── config.py               all constants (addresses, rate, RTTs, buffers)
│   ├── topology.py             Mininet topology, Linux routers, static routes, tc bottleneck
│   ├── flows.py                one measurement: samplers + iperf3 + tcpdump
│   ├── sampler.py              ss cwnd/RTT sampler
│   ├── qdisc_sampler.py        tc queue sampler
│   ├── run_experiments.py      runs E1/E2/E3
│   ├── analyze.py              metrics, mean ± std, plots
│   ├── plot_run.py             plot of a single run
│   ├── pcap_analysis.py        annotated graphs from .pcapng (tshark)
│   ├── tahoe_reno_sim.py       Tahoe/Reno simulator
│   ├── compare_sim_kernel.py   simulator vs kernel Reno
│   ├── make_report.py          builds Technical_Report.pdf
│   ├── demo.py                 live proof of concept
│   ├── parsers.py              ss / tc / iperf3 parsers, Jain's index
│   └── selftest.py             unit tests
├── results/                    raw data of every run + summary tables
├── captures/                   .pcapng files + annotated analysis
├── figures/                    graphs used in the report
└── screenshots/                Wireshark screenshots
```

---

## AI-use disclosure

Claude (Anthropic) was used to write the lab scripts and documentation and to structure the
report. The experiments were run by the team on our own VM, and all results come from those
runs. Details are in [AI_DISCLOSURE.md](AI_DISCLOSURE.md).

## References

1. J. Kurose and K. Ross, *Computer Networking: A Top-Down Approach*, 9th ed., Sections 3.5–3.7.
2. M. Allman, V. Paxson and E. Blanton, *TCP Congestion Control*, RFC 5681, 2009.
3. S. Ha, I. Rhee and L. Xu, *CUBIC: A New TCP-Friendly High-Speed TCP Variant*, ACM SIGOPS OSR, 2008.
4. N. Cardwell et al., *BBR: Congestion-Based Congestion Control*, ACM Queue 14(5), 2016.
5. R. Jain, D. Chiu and W. Hawe, *A Quantitative Measure of Fairness and Discrimination for Resource Allocation in Shared Computer Systems*, DEC TR-301, 1984.
