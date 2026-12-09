"""Packets from a network interface or a pcap file, as `decode.Packet`s. The only module that imports Scapy.

Both sources call `sink` from their own thread, once per packet. A live capture also appends every packet, whole,
to a pcap file. The layers are imported here, before any pcap opens: Scapy reads a pcap's packets as raw bytes
if the layer of its link type is not loaded yet.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path

from scapy.interfaces import get_working_ifaces
from scapy.layers.inet import ICMP, IP, TCP, UDP
from scapy.layers.inet6 import IPv6
from scapy.layers.l2 import ARP, Ether
from scapy.sendrecv import AsyncSniffer
from scapy.utils import PcapReader, PcapWriter

from .decode import Packet

Sink = Callable[[Packet], None]


def interfaces() -> list[tuple[str, str]]:
    """Returns the interfaces Scapy can capture on: each name, and a label with its description and IPv4 address.

    Link-local (169.254.x.x) interfaces come first: the units use APIPA addresses.
    """
    out = []
    for i in get_working_ifaces():
        ip = i.ip or "no IPv4"
        out.append((i.name, f"{i.name} · {ip} · {i.description}" if i.description != i.name else f"{i.name} · {ip}"))
    return sorted(out, key=lambda item: "· 169.254." not in item[1])


def to_packet(pkt) -> Packet:
    """Returns Scapy packet `pkt` as a `Packet`.

    The TCP and UDP payloads are cut to the IP length: Ethernet pads short frames, such as bare ACKs, with
    bytes that are not payload.
    """
    t, summary = float(pkt.time), pkt.summary()
    ip = pkt[IP] if IP in pkt else pkt[IPv6] if IPv6 in pkt else None
    if ip is not None and (TCP in pkt or UDP in pkt):
        l4 = pkt[TCP] if TCP in pkt else pkt[UDP]
        size = ip.len - ip.ihl * 4 if IP in pkt else ip.plen
        size -= l4.dataofs * 4 if TCP in pkt else 8
        payload = bytes(l4.payload)[: max(size, 0)]
        if TCP in pkt:
            return Packet(t, "TCP", ip.src, ip.dst, l4.sport, l4.dport, payload, l4.seq, str(l4.flags), summary)
        return Packet(t, "UDP", ip.src, ip.dst, l4.sport, l4.dport, payload, summary=summary)
    if ARP in pkt:
        return Packet(t, "ARP", pkt[ARP].psrc, pkt[ARP].pdst, summary=summary)
    if ip is not None:
        proto = "ICMP" if ICMP in pkt else ip.name
        return Packet(t, proto, ip.src, ip.dst, payload=bytes(ip.payload), summary=summary)
    src, dst = (pkt[Ether].src, pkt[Ether].dst) if Ether in pkt else ("", "")
    return Packet(t, pkt.lastlayer().name, src, dst, payload=bytes(pkt.payload), summary=summary)


class Live:
    """Captures on interface `iface`, through BPF filter `bpf` if given. Appends each packet to pcap file `pcap`."""

    def __init__(self, iface: str, pcap: Path, sink: Sink, bpf: str | None = None) -> None:
        self.label = f"live on {iface}"
        self._writer = PcapWriter(str(pcap), append=True, sync=True)
        self._lock = threading.Lock()

        def on_packet(pkt) -> None:
            with self._lock:
                self._writer.write(pkt)
            sink(to_packet(pkt))

        self._sniffer = AsyncSniffer(iface=iface, filter=bpf, prn=on_packet, store=False)

    def start(self) -> None:
        """Starts capturing. Raises RuntimeError if Scapy cannot open the interface: no Npcap, or no capture rights.

        Scapy keeps the error of a failed open aside and still says it runs: the thread tells the truth.
        """
        self._sniffer.start()
        time.sleep(0.3)
        if self._sniffer.exception is not None or not self._sniffer.thread.is_alive():
            raise RuntimeError(f"cannot capture: {self._sniffer.exception or 'the sniffer stopped'}")

    def stop(self) -> None:
        """Stops capturing and closes the pcap. Never raises: a sniffer that failed to start has nothing to stop."""
        try:
            self._sniffer.stop()
        except Exception:  # noqa: BLE001: Scapy raises the start error again here
            pass
        with self._lock:
            self._writer.close()


class Replay:
    """Plays pcap file `path` as if live, `speed` times faster. Speed 0 plays it as fast as it reads."""

    def __init__(self, path: Path, sink: Sink, speed: float = 1.0) -> None:
        self.label = f"replay of {path.name}"
        self._path, self._sink, self._speed = path, sink, speed
        self._stopped = threading.Event()
        self._thread = threading.Thread(target=self._play, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stopped.set()

    def _play(self) -> None:
        first = start = None
        with PcapReader(str(self._path)) as reader:
            for pkt in reader:
                if self._stopped.is_set():
                    return
                if self._speed > 0:
                    first = first if first is not None else float(pkt.time)
                    start = start if start is not None else time.monotonic()
                    wait = (float(pkt.time) - first) / self._speed - (time.monotonic() - start)
                    if wait > 0 and self._stopped.wait(wait):
                        return
                self._sink(to_packet(pkt))
