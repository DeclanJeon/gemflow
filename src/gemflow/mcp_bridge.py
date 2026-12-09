"""Share one stdio MCP server (gflow) behind gemflow's central HTTP server.

``gflow mcp run`` speaks stdio only, so every agent session used to spawn its own copy. The bridge keeps exactly one
upstream gflow MCP process, owned by the shared gemflow server, and forwards ``tools/list`` / ``tools/call`` to it.
The upstream client runs in its own thread and event loop, so it is independent of how the gemflow server itself runs.
If the upstream process dies, the next call starts a fresh one.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
from collections.abc import Awaitable, Callable
from typing import Any

log = logging.getLogger("gemflow.mcp_bridge")


class BridgeError(RuntimeError):
    pass


class StdioBridge:
    def __init__(self, command: str, args: list[str], env: dict[str, str] | None = None,
                 start_timeout: float = 90.0, call_timeout: float | None = 3600.0,
                 watch: str | Callable[[], str | None] | None = None) -> None:
        self.command, self.args, self.env = command, list(args), env
        # A file whose mtime changes when the upstream program is upgraded (gemflow's updater reinstalls gflow):
        # the bridge then restarts the upstream between calls, so agents never talk to a stale gflow for long.
        self.watch = watch
        self._watch_mtime: float | None = None
        self._inflight = 0
        self.start_timeout, self.call_timeout = start_timeout, call_timeout
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._session: Any = None
        self._stop: asyncio.Event | None = None
        self._tools: list[Any] | None = None

    # ---- lifecycle -------------------------------------------------------------------------
    def alive(self) -> bool:
        return self._session is not None and self._thread is not None and self._thread.is_alive()

    def _start(self) -> None:
        from mcp.client.session import ClientSession
        from mcp.client.stdio import StdioServerParameters, stdio_client

        params = StdioServerParameters(command=self.command, args=self.args,
                                       env={**os.environ, **(self.env or {})})
        ready = threading.Event()
        errors: list[BaseException] = []

        async def main() -> None:
            try:
                async with stdio_client(params) as streams:
                    read, write = streams[0], streams[1]
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        self._stop = asyncio.Event()
                        self._session = session
                        ready.set()
                        await self._stop.wait()
            except BaseException as e:  # noqa: BLE001 - reported to the caller that is waiting on `ready`
                errors.append(e)
            finally:
                self._session = None
                self._tools = None
                ready.set()

        def runner() -> None:
            loop = asyncio.new_event_loop()
            self._loop = loop
            try:
                loop.run_until_complete(main())
            finally:
                loop.close()

        self._thread = threading.Thread(target=runner, name="gflow-mcp-bridge", daemon=True)
        self._thread.start()
        if not ready.wait(self.start_timeout) or self._session is None:
            detail = f"{type(errors[0]).__name__}: {errors[0]}" if errors else "시작 시간 초과"
            raise BridgeError(f"{self.command} {' '.join(self.args)} 시작 실패: {detail}")
        log.info("upstream MCP started: %s %s", self.command, " ".join(self.args))

    def _mtime(self) -> tuple[str, float] | None:
        path = self.watch() if callable(self.watch) else self.watch
        try:
            return (path, os.stat(path).st_mtime) if path else None
        except OSError:
            return None

    def _ensure(self) -> None:
        with self._lock:
            if self.alive() and self.watch and self._inflight == 0 and self._mtime() != self._watch_mtime:
                log.info("upstream program changed on disk: restarting %s", self.command)
                self.close()
            if not self.alive():
                self._watch_mtime = self._mtime()
                self._start()

    def close(self) -> None:
        loop, stop, thread = self._loop, self._stop, self._thread
        if loop is not None and stop is not None and thread is not None and thread.is_alive():
            try:
                loop.call_soon_threadsafe(stop.set)
            except RuntimeError:
                pass  # loop already closed
            thread.join(10)
        self._session = None
        self._tools = None

    def _run(self, fn: Callable[[Any], Awaitable[Any]], timeout: float | None) -> Any:
        self._ensure()
        assert self._loop is not None
        with self._lock:
            self._inflight += 1
        fut = asyncio.run_coroutine_threadsafe(fn(self._session), self._loop)
        try:
            return fut.result(timeout)
        except TimeoutError as e:
            fut.cancel()
            raise BridgeError("gflow MCP 응답 시간 초과 (작업은 계속 진행됐을 수 있음)") from e
        except Exception as e:
            if "connection closed" in str(e).lower():
                self.close()  # the upstream process died: the next call starts a fresh one
                raise BridgeError("gflow MCP 프로세스가 종료됨 — 다음 호출에서 다시 시작합니다") from e
            raise
        finally:
            with self._lock:
                self._inflight -= 1

    # ---- MCP --------------------------------------------------------------------------------
    def list_tools(self) -> list[Any]:
        if self._tools is not None and self.alive() and (not self.watch or self._mtime() == self._watch_mtime):
            return self._tools
        res = self._run(lambda s: s.list_tools(), 120)
        self._tools = list(res.tools)
        return self._tools

    def names(self) -> set[str]:
        try:
            return {t.name for t in self.list_tools()}
        except BridgeError:
            return set()

    def schema(self, name: str) -> dict | None:
        for t in self._tools or []:
            if t.name == name:
                return t.input_schema
        return None

    def call_tool(self, name: str, arguments: dict | None) -> Any:
        return self._run(lambda s: s.call_tool(name, arguments or {}), self.call_timeout)
