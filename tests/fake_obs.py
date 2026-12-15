"""A small obs-websocket 5 server on a real socket, so tests can walk OBS through its states."""

import base64
import hashlib
import json
import socket
import struct
import threading


class FakeObs:
    def __init__(self, record_dir, port=0):
        self.record_dir = str(record_dir)
        self.loading, self.enabled, self.running = True, False, False
        self.start_fails = self.hang_up_on_save = False
        self.starts = 0
        self.srv = socket.create_server(("127.0.0.1", port))
        self.port = self.srv.getsockname()[1]
        self.conns = []
        threading.Thread(target=self._accept, daemon=True).start()

    def close(self):
        self.srv.close()
        for c in self.conns:
            try:
                c.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            c.close()

    def _accept(self):
        while True:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            self.conns.append(c)
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def _serve(self, c):
        try:
            f = c.makefile("rb")
            key = b""
            while (line := f.readline().strip()):
                if line.lower().startswith(b"sec-websocket-key:"):
                    key = line.split(b":", 1)[1].strip()
            accept = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
            c.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                      b"Connection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n")
            self._send(c, {"op": 0, "d": {"rpcVersion": 1}})
            while True:
                head = f.read(2)
                if len(head) < 2:
                    return
                n = head[1] & 127
                if n == 126:
                    n = struct.unpack(">H", f.read(2))[0]
                mask = f.read(4)
                msg = json.loads(bytes(b ^ mask[i % 4] for i, b in enumerate(f.read(n))))
                if msg["op"] == 1:
                    self._send(c, {"op": 2, "d": {"negotiatedRpcVersion": 1}})
                else:
                    self._reply(c, msg["d"])
        except (OSError, ValueError):
            return

    def _send(self, c, obj):
        data = json.dumps(obj).encode()
        head = bytes([0x81, len(data)]) if len(data) < 126 else b"\x81\x7e" + struct.pack(">H", len(data))
        c.sendall(head + data)

    def _reply(self, c, d):
        kind, code, data = d["requestType"], 100, {}
        if self.loading:
            code = 207
        elif kind in ("GetReplayBufferStatus", "StartReplayBuffer") and not self.enabled:
            code = 604
        elif kind == "StartReplayBuffer":
            self.starts += 1
            if self.start_fails:
                code = 500
            else:
                self.running = True
        elif kind == "SaveReplayBuffer" and self.hang_up_on_save:
            self.close()
            return
        elif kind == "GetReplayBufferStatus":
            data = {"outputActive": self.running}
        elif kind == "GetRecordDirectory":
            data = {"recordDirectory": self.record_dir}
        self._send(c, {"op": 7, "d": {"requestType": kind, "requestId": d["requestId"], "responseData": data,
                                      "requestStatus": {"result": code == 100, "code": code}}})
