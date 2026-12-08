"""Match Home Assistant API calls in a packet capture to their source IP.

The recorder stores the account behind every action but never the network
origin, so a stolen token and the real resident look the same in the database.
A capture taken on the HA host is the only source that can tell them apart.
This reads an HTTP capture of the HA port and lists every API request with its
time, source IP, method, path, the entity in the body, and the response status.

Cleartext HTTP only (http://, not https). Written for a tcpdump capture taken
with `-i any` on Linux, so it expects the Linux "cooked v2" (SLL2) link type;
plain Ethernet is handled too. Standard library only.

Usage:
    python hometrace/pcap_match.py capture.pcap --port 8123 \
        --label 192.168.1.224=attacker-PC --label 192.168.1.232=resident-phone \
        --out calls.csv
"""
from __future__ import annotations

import argparse
import csv
import json
import struct
import sys
from datetime import datetime, timezone
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
    _TZ = ZoneInfo("America/New_York")
except Exception:  # tzdata missing on Windows
    _TZ = None

LINKTYPE_ETHERNET = 1
LINKTYPE_LINUX_SLL = 113
LINKTYPE_LINUX_SLL2 = 276

METHODS = (b"GET ", b"POST ", b"PUT ", b"DELETE ", b"PATCH ", b"HEAD ", b"OPTIONS ")


def read_pcap(path: Path):
    """Yield (ts_epoch, link_bytes) for each record in a classic pcap file."""
    data = path.read_bytes()
    if len(data) < 24:
        raise ValueError("file too short to be a pcap")
    magic = data[:4]
    if magic in (b"\xd4\xc3\xb2\xa1", b"\xa1\xb2\xc3\xd4"):
        le = magic == b"\xd4\xc3\xb2\xa1"
        nano = False
    elif magic in (b"\x4d\x3c\xb2\xa1", b"\xa1\xb2\x3c\x4d"):
        le = magic == b"\x4d\x3c\xb2\xa1"
        nano = True
    else:
        raise ValueError(f"not a classic pcap (magic {magic.hex()}); pcapng is not supported")
    end = "<" if le else ">"
    linktype = struct.unpack(end + "I", data[20:24])[0]
    off = 24
    n = len(data)
    while off + 16 <= n:
        ts_sec, ts_sub, incl, _orig = struct.unpack(end + "IIII", data[off:off + 16])
        off += 16
        pkt = data[off:off + incl]
        off += incl
        if len(pkt) < incl:
            break  # truncated final record
        ts = ts_sec + (ts_sub / 1e9 if nano else ts_sub / 1e6)
        yield ts, linktype, pkt


def strip_link(linktype: int, pkt: bytes):
    """Return (ethertype, l3_payload) or (None, None) if not parseable."""
    if linktype == LINKTYPE_LINUX_SLL2:
        if len(pkt) < 20:
            return None, None
        ethertype = struct.unpack(">H", pkt[0:2])[0]
        return ethertype, pkt[20:]
    if linktype == LINKTYPE_LINUX_SLL:
        if len(pkt) < 16:
            return None, None
        ethertype = struct.unpack(">H", pkt[14:16])[0]
        return ethertype, pkt[16:]
    if linktype == LINKTYPE_ETHERNET:
        if len(pkt) < 14:
            return None, None
        ethertype = struct.unpack(">H", pkt[12:14])[0]
        payload = pkt[14:]
        if ethertype == 0x8100 and len(payload) >= 4:  # VLAN tag
            ethertype = struct.unpack(">H", payload[2:4])[0]
            payload = payload[4:]
        return ethertype, payload
    return None, None


def parse_ipv4_tcp(l3: bytes):
    """Return (src_ip, dst_ip, src_port, dst_port, tcp_payload) for IPv4/TCP, else None."""
    if len(l3) < 20:
        return None
    ver_ihl = l3[0]
    if ver_ihl >> 4 != 4:
        return None
    ihl = (ver_ihl & 0x0F) * 4
    if ihl < 20 or len(l3) < ihl:
        return None
    proto = l3[9]
    if proto != 6:  # TCP
        return None
    src_ip = ".".join(str(b) for b in l3[12:16])
    dst_ip = ".".join(str(b) for b in l3[16:20])
    total_len = struct.unpack(">H", l3[2:4])[0]
    ip_payload = l3[ihl:total_len] if 0 < total_len <= len(l3) else l3[ihl:]
    if len(ip_payload) < 20:
        return None
    src_port, dst_port = struct.unpack(">HH", ip_payload[0:4])
    data_off = (ip_payload[12] >> 4) * 4
    if data_off < 20 or len(ip_payload) < data_off:
        return None
    return src_ip, dst_ip, src_port, dst_port, ip_payload[data_off:]


def entity_from(path: str, body: bytes):
    """Best-effort entity id: from the JSON body, else from the path."""
    if body:
        try:
            obj = json.loads(body.decode("utf-8", "replace"))
            ent = obj.get("entity_id")
            if isinstance(ent, list):
                return ",".join(ent)
            if ent:
                return str(ent)
        except Exception:
            pass
    return ""


def fmt_time(ts: float) -> str:
    dt = datetime.fromtimestamp(ts, timezone.utc)
    if _TZ is not None:
        dt = dt.astimezone(_TZ)
    return dt.strftime("%Y-%m-%d %H:%M:%S.") + f"{dt.microsecond // 1000:03d}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pcap", type=Path)
    ap.add_argument("--port", type=int, default=8123, help="HA server port (default 8123)")
    ap.add_argument("--label", action="append", default=[],
                    help="ip=name, repeatable; names the source IP in the output")
    ap.add_argument("--path-prefix", default="/api/",
                    help="only show requests whose path starts with this (default /api/)")
    ap.add_argument("--all-paths", action="store_true", help="show every request path")
    ap.add_argument("--out", type=Path, help="write the calls to this CSV")
    args = ap.parse_args()

    labels = {}
    for item in args.label:
        if "=" in item:
            ip, name = item.split("=", 1)
            labels[ip.strip()] = name.strip()

    requests = []          # each: dict with ts, src, method, path, entity, status
    # pending[(cli_ip,cli_port)] = FIFO list of request indices awaiting a response
    pending: dict[tuple, list[int]] = {}
    # a request's JSON body can arrive in a later TCP segment; collect it by stream
    body_wait: dict[tuple, dict] = {}  # stream -> {idx, need, have}

    def finish_body(stream, buf):
        info = body_wait.get(stream)
        if not info:
            return
        info["have"] += buf
        if len(info["have"]) >= info["need"]:
            requests[info["idx"]]["entity"] = entity_from("", info["have"][:info["need"]])
            del body_wait[stream]

    try:
        records = list(read_pcap(args.pcap))
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    for ts, linktype, pkt in records:
        ethertype, l3 = strip_link(linktype, pkt)
        if l3 is None or ethertype != 0x0800:
            continue
        parsed = parse_ipv4_tcp(l3)
        if not parsed:
            continue
        src_ip, dst_ip, src_port, dst_port, payload = parsed
        if not payload:
            continue

        stream = (src_ip, src_port, dst_ip, dst_port)
        if dst_port == args.port and payload[:8].lstrip().startswith(METHODS):
            # a request to the HA server
            head, sep, body = payload.partition(b"\r\n\r\n")
            line = head.split(b"\r\n", 1)[0].decode("latin-1", "replace")
            parts = line.split(" ")
            if len(parts) < 2:
                continue
            method, path = parts[0], parts[1]
            if not args.all_paths and not path.startswith(args.path_prefix):
                continue
            idx = len(requests)
            requests.append({
                "ts": ts, "src": src_ip, "method": method, "path": path,
                "entity": entity_from(path, body), "status": "",
            })
            pending.setdefault((src_ip, src_port), []).append(idx)
            # if the body is promised by Content-Length but not all here, wait for it
            clen = 0
            for h in head.split(b"\r\n"):
                if h[:15].lower() == b"content-length:":
                    try:
                        clen = int(h.split(b":", 1)[1].strip())
                    except ValueError:
                        clen = 0
            if sep and clen and len(body) < clen and not requests[idx]["entity"]:
                body_wait[stream] = {"idx": idx, "need": clen, "have": body}
        elif dst_port == args.port and stream in body_wait:
            # continuation segment carrying the request body
            finish_body(stream, payload)
        elif src_port == args.port and payload[:5] == b"HTTP/":
            # a response from the HA server, back to the client
            q = pending.get((dst_ip, dst_port))
            if q:
                line = payload.split(b"\r\n", 1)[0].decode("latin-1", "replace")
                bits = line.split(" ")
                status = bits[1] if len(bits) > 1 else "?"
                requests[q.pop(0)]["status"] = status

    api = requests
    if not api:
        print("No HTTP API requests found. If the capture is HTTPS this tool cannot read it.")
        return 0

    srcs = {}
    for r in api:
        srcs[r["src"]] = srcs.get(r["src"], 0) + 1
    print(f"{args.pcap.name}: {len(api)} API request(s) to port {args.port}")
    for ip, c in sorted(srcs.items(), key=lambda kv: -kv[1]):
        who = labels.get(ip, "")
        print(f"  {ip:<16}{('('+who+')') if who else '':<22}{c} request(s)")
    print()
    print(f"{'time':<23} {'source':<16} {'who':<16} {'st':<4} {'method':<6} path / entity")
    for r in api:
        who = labels.get(r["src"], "")
        tail = r["path"]
        if r["entity"]:
            tail += f"   [{r['entity']}]"
        print(f"{fmt_time(r['ts']):<23} {r['src']:<16} {who:<16} {r['status']:<4} "
              f"{r['method']:<6} {tail}")

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["local_time", "source_ip", "who", "status", "method", "path", "entity"])
            for r in api:
                w.writerow([fmt_time(r["ts"]), r["src"], labels.get(r["src"], ""),
                            r["status"], r["method"], r["path"], r["entity"]])
        print(f"\nWritten: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
