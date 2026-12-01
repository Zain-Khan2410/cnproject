"""
parsers.py - pure-Python helpers (no Mininet, no numpy) so they can be
unit-tested on any computer with `python3 selftest.py`.

  * parse_ss_output()   : turns the text of `ss -tin` into one dict per socket
  * parse_tc_tbf()      : reads backlog / drops of the tbf qdisc from `tc -s qdisc`
  * parse_iperf_json()  : reads throughput and retransmissions from `iperf3 -J`
  * load_ss_csv()       : loads a sampler CSV and keeps only the data socket
  * jain_index()        : Jain's fairness index
"""
import csv
import json
import re

# ------------------------------------------------------------------ ss -tin
KNOWN_CA = {
    "reno", "cubic", "bbr", "bbr2", "bbr3", "bic", "htcp", "vegas", "westwood",
    "dctcp", "highspeed", "hybla", "illinois", "lp", "nv", "scalable", "veno",
    "yeah", "cdg",
}

_ADDR_RE = re.compile(r"\[?(?:::ffff:)?(\d{1,3}(?:\.\d{1,3}){3})\]?:(\d+)")
_RATE_UNIT = {"bps": 1.0, "Kbps": 1e3, "Mbps": 1e6, "Gbps": 1e9}

_FIELDS = {
    # (?<![a-z_]) makes sure "rtt:" does not match inside "minrtt:" or "mrtt:"
    "cwnd": re.compile(r"(?<![a-z_])cwnd:(\d+)"),
    "ssthresh": re.compile(r"(?<![a-z_])ssthresh:(\d+)"),
    "rtt": re.compile(r"(?<![a-z_])rtt:([\d.]+)/([\d.]+)"),
    "minrtt": re.compile(r"(?<![a-z_])minrtt:([\d.]+)"),
    "bytes_acked": re.compile(r"(?<![a-z_])bytes_acked:(\d+)"),
    "retrans": re.compile(r"(?<![a-z_])retrans:(\d+)/(\d+)"),
    "unacked": re.compile(r"(?<![a-z_])unacked:(\d+)"),
    "mss": re.compile(r"(?<![a-z_])mss:(\d+)"),
    "delivery_rate": re.compile(r"delivery_rate ([\d.]+)([KMG]?bps)"),
    "pacing_rate": re.compile(r"pacing_rate ([\d.]+)([KMG]?bps)"),
}

SS_CSV_COLUMNS = [
    "t_epoch", "local_port", "peer_port", "ca", "cwnd", "ssthresh", "rtt_ms",
    "rttvar_ms", "minrtt_ms", "bytes_acked", "retrans_total", "unacked",
    "mss", "delivery_rate_bps", "pacing_rate_bps",
]


def _rate(match):
    if not match:
        return None
    return float(match.group(1)) * _RATE_UNIT[match.group(2)]


def parse_ss_info(line):
    """Parse the indented info line that `ss -i` prints under each socket."""
    d = {}
    ca = None
    for tok in line.split():
        if tok in KNOWN_CA:
            ca = tok
            break
    d["ca"] = ca
    m = _FIELDS["cwnd"].search(line)
    d["cwnd"] = int(m.group(1)) if m else None
    m = _FIELDS["ssthresh"].search(line)
    d["ssthresh"] = int(m.group(1)) if m else None   # absent = "infinite"
    m = _FIELDS["rtt"].search(line)
    d["rtt_ms"] = float(m.group(1)) if m else None
    d["rttvar_ms"] = float(m.group(2)) if m else None
    m = _FIELDS["minrtt"].search(line)
    d["minrtt_ms"] = float(m.group(1)) if m else None
    m = _FIELDS["bytes_acked"].search(line)
    d["bytes_acked"] = int(m.group(1)) if m else 0
    m = _FIELDS["retrans"].search(line)
    d["retrans_total"] = int(m.group(2)) if m else 0  # "retrans:now/total"
    m = _FIELDS["unacked"].search(line)
    d["unacked"] = int(m.group(1)) if m else 0
    m = _FIELDS["mss"].search(line)
    d["mss"] = int(m.group(1)) if m else None
    d["delivery_rate_bps"] = _rate(_FIELDS["delivery_rate"].search(line))
    d["pacing_rate_bps"] = _rate(_FIELDS["pacing_rate"].search(line))
    return d


def parse_ss_output(text):
    """Return a list of dicts, one per TCP socket, from `ss -tin` output."""
    sockets = []
    current = None
    for raw in text.splitlines():
        if not raw.strip():
            continue
        if raw[0] in " \t":                      # info line of the socket above
            if current is not None:
                current.update(parse_ss_info(raw))
                sockets.append(current)
                current = None
            continue
        addrs = _ADDR_RE.findall(raw)            # socket line (or header)
        if len(addrs) >= 2:
            current = {
                "local_ip": addrs[0][0], "local_port": int(addrs[0][1]),
                "peer_ip": addrs[1][0], "peer_port": int(addrs[1][1]),
            }
        else:
            current = None                       # header line
    return sockets


# ------------------------------------------------------------- tc -s qdisc
_SIZE_UNIT = {"b": 1, "Kb": 1024, "Mb": 1024 * 1024, "Gb": 1024 ** 3}
_SENT_RE = re.compile(r"Sent (\d+) bytes (\d+) pkt \(dropped (\d+), overlimits (\d+)")
_BACKLOG_RE = re.compile(r"backlog ([\d.]+)([KMG]?b) (\d+)p")


def parse_tc_tbf(text):
    """Return backlog and drop counters of the tbf qdisc in `tc -s qdisc show`."""
    blocks = []
    for line in text.splitlines():
        if line.startswith("qdisc "):
            blocks.append([line])
        elif blocks:
            blocks[-1].append(line)
    for block in blocks:
        if block[0].split()[1] != "tbf":
            continue
        body = "\n".join(block)
        sent = _SENT_RE.search(body)
        back = _BACKLOG_RE.search(body)
        if not sent or not back:
            return None
        return {
            "sent_bytes": int(sent.group(1)),
            "sent_pkts": int(sent.group(2)),
            "dropped": int(sent.group(3)),
            "overlimits": int(sent.group(4)),
            "backlog_bytes": int(round(float(back.group(1)) * _SIZE_UNIT[back.group(2)])),
            "backlog_pkts": int(back.group(3)),
        }
    return None


# ---------------------------------------------------------------- iperf3 -J
def parse_iperf_json(text_or_dict):
    """Summary numbers of one iperf3 client run (sender side JSON)."""
    data = text_or_dict
    if not isinstance(data, dict):
        data = json.loads(text_or_dict)
    if "error" in data and "end" not in data:
        raise RuntimeError("iperf3 error: %s" % data["error"])
    end = data["end"]
    sent = end.get("sum_sent", {})
    recv = end.get("sum_received", {})
    intervals = []
    for it in data.get("intervals", []):
        s = it.get("sum", {})
        intervals.append({
            "start": s.get("start"), "end": s.get("end"),
            "bps": s.get("bits_per_second"), "retrans": s.get("retransmits", 0),
        })
    return {
        "throughput_bps": recv.get("bits_per_second", 0.0),   # goodput at receiver
        "sender_bps": sent.get("bits_per_second", 0.0),
        "retransmits": sent.get("retransmits", 0),
        "bytes_received": recv.get("bytes", 0),
        "cc_reported": end.get("sender_tcp_congestion"),
        "intervals": intervals,
        "error": data.get("error"),
    }


# ------------------------------------------------------------- sampler CSV
def _num(v):
    if v is None or v == "":
        return None
    try:
        f = float(v)
    except ValueError:
        return v
    return int(f) if f.is_integer() and "." not in str(v) else f


def load_ss_csv(path):
    """Load a sampler CSV and return only the rows of the *data* socket.

    iperf3 opens two connections to the same port: a tiny control connection
    and the data connection. The data connection is the one that delivered
    the most bytes, so we keep the socket with the largest bytes_acked.
    """
    rows = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            rows.append({k: (_num(v) if k != "ca" else v) for k, v in r.items()})
    if not rows:
        return []
    best = {}
    for r in rows:
        p = r["local_port"]
        best[p] = max(best.get(p, 0), r["bytes_acked"] or 0)
    data_port = max(best, key=lambda p: best[p])
    return [r for r in rows if r["local_port"] == data_port]


# ------------------------------------------------------------------- fairness
def jain_index(values):
    """Jain's fairness index: (sum x)^2 / (n * sum x^2).

    1.0 = perfectly fair, 1/n = one flow takes everything.
    """
    xs = [float(v) for v in values]
    n = len(xs)
    sq = sum(x * x for x in xs)
    if n == 0 or sq == 0:
        return 0.0
    return sum(xs) ** 2 / (n * sq)
