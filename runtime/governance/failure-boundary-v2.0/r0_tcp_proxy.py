#!/usr/bin/env python3
import argparse, asyncio, json, os, signal
from pathlib import Path

class Proxy:
    def __init__(self, remote_host, remote_port, control_file):
        self.remote_host = remote_host
        self.remote_port = remote_port
        self.control_file = Path(control_file)
        self.connections = set()

    def mode(self):
        try:
            data = json.loads(self.control_file.read_text())
            return data.get("mode", "FORWARD")
        except Exception:
            return "FORWARD"

    async def relay(self, reader, writer, direction):
        try:
            while True:
                data = await reader.read(65536)
                if not data:
                    break
                while self.mode() == "BLACKHOLE":
                    await asyncio.sleep(0.2)
                writer.write(data)
                await writer.drain()
        except Exception:
            pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    async def handle(self, client_reader, client_writer):
        try:
            upstream_reader, upstream_writer = await asyncio.open_connection(
                self.remote_host, self.remote_port
            )
        except Exception:
            client_writer.close()
            await client_writer.wait_closed()
            return

        task1 = asyncio.create_task(self.relay(client_reader, upstream_writer, "up"))
        task2 = asyncio.create_task(self.relay(upstream_reader, client_writer, "down"))
        self.connections.update([task1, task2])
        try:
            await asyncio.wait([task1, task2], return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in (task1, task2):
                if not t.done():
                    t.cancel()
            self.connections.difference_update([task1, task2])
            for w in (client_writer, upstream_writer):
                try:
                    w.close()
                    await w.wait_closed()
                except Exception:
                    pass

async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--listen-host", default="127.0.0.1")
    ap.add_argument("--listen-port", type=int, default=0)
    ap.add_argument("--remote-host", required=True)
    ap.add_argument("--remote-port", type=int, required=True)
    ap.add_argument("--control-file", required=True)
    ap.add_argument("--port-file", required=True)
    args = ap.parse_args()

    p = Proxy(args.remote_host, args.remote_port, args.control_file)
    Path(args.control_file).write_text(json.dumps({"mode":"FORWARD"}))

    server = await asyncio.start_server(p.handle, args.listen_host, args.listen_port)
    port = server.sockets[0].getsockname()[1]
    Path(args.port_file).write_text(str(port))
    print(f"PROXY_LISTEN={args.listen_host}:{port}", flush=True)
    print(f"PROXY_REMOTE={args.remote_host}:{args.remote_port}", flush=True)
    print("PROXY_READY=PASS", flush=True)

    async with server:
        await server.serve_forever()

if __name__ == "__main__":
    asyncio.run(main())

