"""The server over real sockets: stream reassembly, replies, events, shared state, close."""

import queue
import socket
import unittest

import zerodsp
from zerodsp import Channel, Command, Param

from zerodsp_sim.core import Kind, Unit, reply
from zerodsp_sim.server import Closed, Connected, Received, Server, parse_address, show_address

TIMEOUT_S = 5


class Serving(unittest.TestCase):
    def setUp(self) -> None:
        self.events: queue.Queue = queue.Queue()
        self.server = Server(Unit(), ("127.0.0.1", 0), self.events.put)
        self.thread = self.server.start()

    def tearDown(self) -> None:
        self.server.close()
        self.thread.join(TIMEOUT_S)

    def connect(self) -> socket.socket:
        sock = socket.create_connection(self.server.address, timeout=TIMEOUT_S)
        self.addCleanup(sock.close)
        return sock

    def receive(self, sock: socket.socket, n: int) -> bytes:
        data = b""
        while len(data) < n:
            data += sock.recv(n - len(data))
        return data

    def next_event(self):
        return self.events.get(timeout=TIMEOUT_S)

    def test_frames_in_one_write_and_across_writes_are_all_answered(self) -> None:
        mute = Command(Param.MUTE, Channel.OUT1, 1).encode(1)
        gain = Command(Param.GAIN, Channel.OUT1, -6).encode(2)
        sock = self.connect()
        sock.sendall(mute + gain[:5])
        self.assertEqual(self.receive(sock, 41), reply(1))
        sock.sendall(gain[5:] + zerodsp.poll(3))
        self.assertEqual(self.receive(sock, 82), reply(2) + reply(3))
        sock.close()

        self.assertIsInstance(self.next_event(), Connected)
        received = [self.next_event() for _ in range(3)]
        self.assertEqual([e.outcome.kind for e in received], [Kind.SET, Kind.SET, Kind.POLL])
        self.assertEqual([e.frame for e in received], [mute, gain, zerodsp.poll(3)])
        closed = self.next_event()
        self.assertEqual((type(closed), closed.frames, closed.polls, closed.leftover), (Closed, 2, 1, 0))

    def test_clients_share_one_state_and_count_sequence_bytes_apart(self) -> None:
        first, second = self.connect(), self.connect()
        first.sendall(Command(Param.GAIN, Channel.IN1, -6).encode(1))
        self.receive(first, 41)
        second.sendall(Command(Param.GAIN, Channel.IN1, -12).encode(1))
        self.receive(second, 41)
        events = [self.next_event() for _ in range(4)]
        effects = [e.outcome.effect for e in events if isinstance(e, Received)]
        self.assertEqual(effects, ["was 0", "was -6"])
        self.assertTrue(all(e.outcome.expected is None for e in events if isinstance(e, Received)))
        self.assertEqual(self.server.snapshot()[(Param.GAIN, Channel.IN1, 0)], -12.0)

    def test_close_stops_accepting(self) -> None:
        self.server.close()
        self.thread.join(TIMEOUT_S)
        self.assertFalse(self.thread.is_alive())
        with self.assertRaises(OSError):
            socket.create_connection(self.server.address, timeout=1)


class Addresses(unittest.TestCase):
    def test_parse_and_show(self) -> None:
        cases = {"127.0.0.1:9": ("127.0.0.1", 9), "0.0.0.0": ("0.0.0.0", 50675), "[::1]:9": ("::1", 9), "[::1]": ("::1", 50675)}
        self.assertEqual({text: parse_address(text) for text in cases}, cases)
        self.assertEqual([show_address(a) for a in cases.values()], ["127.0.0.1:9", "0.0.0.0:50675", "[::1]:9", "[::1]:50675"])
        with self.assertRaises(ValueError):
            parse_address("localhost:http")


if __name__ == "__main__":
    unittest.main()
