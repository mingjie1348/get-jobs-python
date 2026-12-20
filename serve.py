"""Run both ports in ONE process so task state / SSE subscribers are shared."""
import asyncio
import os

import uvicorn

from app import app

PORT_API = int(os.environ.get("PORT_API", "9527"))
PORT_WEB = int(os.environ.get("PORT_WEB", "6866"))


async def main():
    servers = []
    for port in (PORT_API, PORT_WEB):
        cfg = uvicorn.Config(app, host="0.0.0.0", port=port, log_level="info",
                             access_log=True)
        srv = uvicorn.Server(cfg)
        srv.install_signal_handlers = lambda: None  # multiple servers, one loop
        servers.append(srv)
    await asyncio.gather(*(s.serve() for s in servers))


if __name__ == "__main__":
    print("Get Jobs Python edition -> API :%s  UI :%s (single process)" % (PORT_API, PORT_WEB))
    asyncio.run(main())
