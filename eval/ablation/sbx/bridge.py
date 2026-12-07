"""Runs inside the sandbox: 127.0.0.1:3128 -> /run/px/sock (the host proxy). The sandbox's only route out."""
import asyncio
async def pipe(r, w):
    try:
        while (b := await r.read(65536)): w.write(b); await w.drain()
    except Exception: pass
    finally:
        try: w.close()
        except Exception: pass
async def handle(r, w):
    try:
        ur, uw = await asyncio.open_unix_connection("/run/px/sock")
        await asyncio.gather(pipe(r, uw), pipe(ur, w))
    except Exception:
        w.close()
async def main():
    s = await asyncio.start_server(handle, "127.0.0.1", 3128)
    async with s: await s.serve_forever()
asyncio.run(main())
