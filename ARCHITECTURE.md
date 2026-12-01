# Architecture Diagram and Addressing Plan

Project No. 10: TCP Congestion Control Lab: Reno, CUBIC and BBR under Controlled Bottlenecks

## 1. Topology (routed dumbbell in Mininet)

```mermaid
flowchart LR
    subgraph A["Subnet A: 10.0.1.0/24 (senders)"]
        h1["h1<br/>10.0.1.10<br/>iperf3 client"]
        h2["h2<br/>10.0.1.11<br/>iperf3 client"]
        s1(["s1<br/>OVS bridge"])
    end
    subgraph B["Subnet B: 10.0.2.0/24 (bottleneck link)"]
        r1["R1 (Linux router)<br/>eth0 10.0.1.1<br/>eth1 10.0.2.1<br/>tc: netem + tbf"]
        r2["R2 (Linux router)<br/>eth1 10.0.2.2<br/>eth0 10.0.3.1"]
    end
    subgraph C["Subnet C: 10.0.3.0/24 (receivers)"]
        s2(["s2<br/>OVS bridge"])
        h3["h3<br/>10.0.3.10<br/>iperf3 server :5201"]
        h4["h4<br/>10.0.3.11<br/>iperf3 server :5202"]
    end
    h1 --- s1
    h2 --- s1
    s1 --- r1
    r1 == "10 Mbit/s, RTT 20/50/100 ms,<br/>buffer 0.5/1/2 x BDP" ==> r2
    r2 --- s2
    s2 --- h3
    s2 --- h4
```

Plain-text version:

```
 h1 10.0.1.10 ─┐                                                              ┌─ h3 10.0.3.10 (iperf3 :5201)
               ├─ s1 ── r1-eth0 [ R1 ] r1-eth1 ══════════ r2-eth1 [ R2 ] r2-eth0 ── s2 ─┤
 h2 10.0.1.11 ─┘       10.0.1.1          10.0.2.1  bottleneck  10.0.2.2        10.0.3.1  └─ h4 10.0.3.11 (iperf3 :5202)
 \_________ Subnet A 10.0.1.0/24 _______/ \____ Subnet B 10.0.2.0/24 ____/ \______ Subnet C 10.0.3.0/24 ______/
```

## 2. Devices

| Device | Type (Mininet) | Role | Software running on it |
|---|---|---|---|
| h1 | Host (network namespace) | Sender of flow 1 | iperf3 client, `sampler.py` (ss), tcpdump |
| h2 | Host | Sender of flow 2 | iperf3 client, `sampler.py` (ss) |
| h3 | Host | Receiver of flow 1 | iperf3 server, port 5201 |
| h4 | Host | Receiver of flow 2 | iperf3 server, port 5202 |
| R1 | Node with `net.ipv4.ip_forward=1` | Router, **bottleneck** (tc on r1-eth1) | `qdisc_sampler.py` (tc) |
| R2 | Node with `net.ipv4.ip_forward=1` | Router | - |
| s1, s2 | OVSBridge (standalone, no controller) | Layer-2 switches of subnets A and C | - |

All nodes share the VM's Linux kernel, so every TCP algorithm is the real kernel
implementation (`tcp_reno`, `tcp_cubic`, `tcp_bbr`).

## 3. Addressing plan

| Subnet | Network | Mask | Device / interface | IP address | Gateway |
|---|---|---|---|---|---|
| A (senders) | 10.0.1.0 | /24 (255.255.255.0) | h1-eth0 | 10.0.1.10 | 10.0.1.1 |
| | | | h2-eth0 | 10.0.1.11 | 10.0.1.1 |
| | | | r1-eth0 | 10.0.1.1 | - |
| B (bottleneck) | 10.0.2.0 | /24 | r1-eth1 | 10.0.2.1 | - |
| | | | r2-eth1 | 10.0.2.2 | - |
| C (receivers) | 10.0.3.0 | /24 | r2-eth0 | 10.0.3.1 | - |
| | | | h3-eth0 | 10.0.3.10 | 10.0.3.1 |
| | | | h4-eth0 | 10.0.3.11 | 10.0.3.1 |

## 4. Static routing tables

| Node | Destination | Next hop | Interface |
|---|---|---|---|
| h1, h2 | 10.0.1.0/24 | directly connected | hX-eth0 |
| h1, h2 | default | 10.0.1.1 (R1) | hX-eth0 |
| R1 | 10.0.1.0/24 | directly connected | r1-eth0 |
| R1 | 10.0.2.0/24 | directly connected | r1-eth1 |
| R1 | **10.0.3.0/24** | **10.0.2.2 (R2)** | r1-eth1 |
| R2 | 10.0.2.0/24 | directly connected | r2-eth1 |
| R2 | 10.0.3.0/24 | directly connected | r2-eth0 |
| R2 | **10.0.1.0/24** | **10.0.2.1 (R1)** | r2-eth1 |
| h3, h4 | 10.0.3.0/24 | directly connected | hX-eth0 |
| h3, h4 | default | 10.0.3.1 (R2) | hX-eth0 |

Traceroute h1 → h3 therefore has three hops: `10.0.1.1 → 10.0.2.2 → 10.0.3.10`.

## 5. Ports and communication flows

| Flow | Source | Destination | Protocol / port | Used in |
|---|---|---|---|---|
| Flow 1 (data) | h1 10.0.1.10, ephemeral port | h3 10.0.3.10 | TCP 5201 (iperf3) | E1, E2, E3, demo |
| Flow 1 (control) | h1, ephemeral port | h3 | TCP 5201 (iperf3 control connection) | all |
| Flow 2 (data) | h2 10.0.1.11, ephemeral port | h4 10.0.3.11 | TCP 5202 (iperf3) | E3, demo |
| ACKs | h3 / h4 | h1 / h2 | TCP (reverse direction) | all |
| Reachability test | h1 | h3 | ICMP echo (ping) | topology check |
| Path test | h1 | h3 | UDP 33434+ probes, ICMP Time Exceeded replies (traceroute) | topology check |

Data path of flow 1: `h1 → s1 → R1 (netem delay → tbf queue/rate) → R2 → s2 → h3`.
ACK path: `h3 → s2 → R2 → R1 → s1 → h1` (no shaping in this direction).

## 6. Bottleneck configuration (on R1, interface r1-eth1, direction R1 → R2)

```
tc qdisc add dev r1-eth1 root handle 1: netem delay <RTT>ms limit 10000
tc qdisc add dev r1-eth1 parent 1:1 handle 10: tbf rate 10mbit burst 10000 limit <k x BDP bytes>
```

| Parameter | Values | Implemented by |
|---|---|---|
| Bottleneck rate | 10 Mbit/s | tbf `rate` |
| Base RTT | 20, 50, 100 ms | netem `delay` |
| Buffer | 0.5, 1, 2 × BDP (bytes) | tbf `limit` (tail drop) |
| BDP | 25 KB (20 ms), 62.5 KB (50 ms), 125 KB (100 ms) | rate × RTT / 8 |
| Access links | unshaped (veth) | - |
| NIC offloads | TSO, GSO, GRO off on all interfaces | ethtool |

## 7. Measurement points

| What | Where | Tool | Interval |
|---|---|---|---|
| cwnd, ssthresh, RTT, retransmissions | h1, h2 (sender sockets) | `ss -tin` | 50 ms |
| Queue backlog, drops | R1 r1-eth1 (tbf) | `tc -s qdisc` | 50 ms |
| Throughput, retransmissions | h1, h2 | `iperf3 -J` | 1 s + total |
| Packets | h1-eth0 | `tcpdump` → `.pcapng` | every packet (128-byte snaplen) |
