"""Connects a container without network to the model server: relay.py unix <socket> <tcp port>  (host) | relay.py tcp <port> <socket>  (container)"""
import asyncio, os, sys
async def pipe(r, w):
    try:
        while b := await r.read(65536): w.write(b); await w.drain()
        w.write_eof()
    except (ConnectionError, OSError): w.close()
async def main():
    mode, a, b = sys.argv[1:]
    async def h(r, w):
        try: r2, w2 = await (asyncio.open_connection("127.0.0.1", int(b)) if mode == "unix" else asyncio.open_unix_connection(b))
        except OSError: return w.close()
        await asyncio.gather(pipe(r, w2), pipe(r2, w)); w.close(); w2.close()
    if mode == "unix":
        if os.path.exists(a): os.remove(a)
        s = await asyncio.start_unix_server(h, a)
    else: s = await asyncio.start_server(h, "127.0.0.1", int(a))
    async with s: await s.serve_forever()
asyncio.run(main())
