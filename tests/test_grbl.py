import threading

import pytest

from backend.machine.grbl_protocol import (
    RX_BUFFER_SIZE,
    Grbl,
    GrblError,
    StreamCancelled,
    clean_line,
    parse_status,
)


class FakeGrbl:
    """Pretends to be GRBL 1.1 on a serial port, enforcing the RX buffer limit."""

    def __init__(self, port, baud, timeout=None, write_timeout=None, *, reject=None, banner=True):
        self.out: list[bytes] = [b"Grbl 1.1h ['$' for help]\r\n"] if banner else []
        self.received: list[str] = []
        self.pending = bytearray()
        self.reject = reject
        self.state = "Idle"
        self.max_buffered = 0
        self.unacked = 0
        self.closed = False
        self.realtime: list[bytes] = []

    # -- serial API used by Grbl
    def write(self, data: bytes):
        for b in data:
            ch = bytes([b])
            if ch in (b"?", b"!", b"~", b"\x18"):
                self._realtime(ch)
                continue
            self.pending += ch
            if ch == b"\n":
                line = self.pending.decode().strip()
                self.unacked += len(self.pending)
                self.max_buffered = max(self.max_buffered, self.unacked)
                assert self.unacked <= RX_BUFFER_SIZE, "RX buffer overflow"
                self.pending.clear()
                self._process(line)
        return len(data)

    def _realtime(self, ch):
        self.realtime.append(ch)
        if ch == b"?":
            self.out.append(f"<{self.state}|MPos:1.000,2.000,0.000|FS:0,0|WCO:1.000,1.000,0.000>\r\n".encode())
        elif ch == b"!":
            self.state = "Hold:0"
        elif ch == b"\x18":
            self.state = "Idle"
            self.out.append(b"Grbl 1.1h ['$' for help]\r\n")

    def _process(self, line):
        self.received.append(line)
        # Acknowledge lazily (one per readline) so the buffer actually fills.
        self.out.append(b"error:20\r\n" if line == self.reject else b"ok\r\n")

    def readline(self):
        if not self.out:
            return b""
        data = self.out.pop(0)
        if data.startswith((b"ok", b"error")):
            # free the oldest line's bytes
            line = self.received[len(self.received) - self._unacked_lines()]
            self.unacked -= len(line) + 1
        return data

    def _unacked_lines(self):
        return sum(1 for d in self.out if d.startswith((b"ok", b"error"))) + 1

    def reset_input_buffer(self):
        self.out = [d for d in self.out if d.startswith((b"ok", b"error"))]

    @property
    def in_waiting(self):
        return len(self.out)

    def close(self):
        self.closed = True


def connect(**fake_kw):
    holder = {}

    def factory(*a, **kw):
        holder["fake"] = FakeGrbl(*a, **kw, **fake_kw)
        return holder["fake"]

    g = Grbl("/dev/fake", serial_factory=factory)
    g.open(wake_timeout=0.5)
    return g, holder["fake"]


def test_clean_line():
    assert clean_line("G1 X1 Y2 ; comment") == "G1X1Y2"
    assert clean_line("(note) G0 X0") == "G0X0"
    assert clean_line("; only comment") == ""


def test_parse_status_computes_wpos():
    st, wco = parse_status("<Run|MPos:5.000,6.000,0.000|FS:100,0|WCO:1.000,2.000,0.000>")
    assert st.state == "Run" and st.wpos == (4, 4, 0) and wco == (1, 2, 0)
    st, _ = parse_status("<Hold:0|MPos:3.000,3.000,0.000>", wco)
    assert st.base_state == "Hold" and st.wpos == (2, 1, 0)


def test_open_reads_banner():
    g, _ = connect()
    assert g.version.startswith("Grbl 1.1")


def test_open_soft_resets_board_without_banner():
    g, fake = connect(banner=False)
    assert b"\x18" in fake.realtime and g.version.startswith("Grbl")


def test_stream_uses_character_counting():
    g, fake = connect()
    program = [f"G1 X{i}.123 Y{i}.456 F200 ; move {i}" for i in range(200)]
    seen = []
    g.stream(program, progress=lambda d, t: seen.append((d, t)))
    assert fake.received == [clean_line(p) for p in program]
    assert seen[-1] == (200, 200)
    # More than one line was in flight at once, but never more than 128 bytes.
    assert len("G1X0.123Y0.456F200\n") < fake.max_buffered <= RX_BUFFER_SIZE


def test_stream_error_names_line_and_stops():
    g, fake = connect(reject="G1X5Y5")
    with pytest.raises(GrblError, match="line 3 'G1X5Y5'"):
        g.stream(["G21", "G90", "G1 X5 Y5", "G1 X6 Y6"])
    assert b"!" in fake.realtime and b"\x18" in fake.realtime


def test_stream_cancel():
    g, fake = connect()
    stop = threading.Event()
    stop.set()
    with pytest.raises(StreamCancelled):
        g.stream(["G1 X1"], stop=stop)
    assert b"\x18" in fake.realtime


def test_rejects_overlong_lines():
    g, _ = connect()
    with pytest.raises(GrblError, match="longer"):
        g.stream(["G1 X" + "1" * 90])


def test_command_returns_replies():
    g, fake = connect()
    assert g.command("$X") == []
    assert fake.received == ["$X"]
