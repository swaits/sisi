"""usage: python3 proxy.py SOCKET LOG HOST_SUFFIX...  Host-side HTTPS CONNECT proxy on a unix socket. Allows CONNECT only to
hosts equal to or ending in '.'+one of the suffixes, port 443; logs every request (allowed or denied) to LOG, one JSON line each.
The sandbox has no network of its own (bwrap --unshare-net); this socket is its only way out."""
import asyncio, json, os, sys, time
SOCK, LOG, ALLOW = sys.argv[1], sys.argv[2], sys.argv[3:]
log = open(LOG, "a", buffering=1)
def ok(h, p): return p == 443 and any(h == a or h.endswith("." + a) for a in ALLOW)
async def pipe(r, w):
    try:
        while (b := await r.read(65536)): w.write(b); await w.drain()
    except Exception: pass
    finally:
        try: w.close()
        except Exception: pass
async def handle(r, w):
    try:
        head = await asyncio.wait_for(r.readuntil(b"\r\n\r\n"), 30)
        line = head.split(b"\r\n", 1)[0].decode("latin1"); parts = line.split()
        meth, target = (parts + ["", ""])[:2]
        host, _, port = target.rpartition(":") if meth == "CONNECT" else (target, "", "0")
        allowed = meth == "CONNECT" and port.isdigit() and ok(host.lower(), int(port))
        log.write(json.dumps({"t": round(time.time(), 1), "method": meth, "target": target[:300], "allowed": allowed}) + "\n")
        if not allowed:
            w.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n"); await w.drain(); w.close(); return
        ur, uw = await asyncio.wait_for(asyncio.open_connection(host, int(port)), 30)
        w.write(b"HTTP/1.1 200 Connection established\r\n\r\n"); await w.drain()
        await asyncio.gather(pipe(r, uw), pipe(ur, w))
    except Exception as e:
        try: w.close()
        except Exception: pass
async def main():
    s = await asyncio.start_unix_server(handle, SOCK); os.chmod(SOCK, 0o600)
    async with s: await s.serve_forever()
asyncio.run(main())
