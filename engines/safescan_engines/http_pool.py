"""Shared connection-pooled httpx.AsyncClient with mock-friendly test passthrough."""

import asyncio
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
import importlib.util
from typing import Any
from weakref import WeakKeyDictionary

import httpx

_HAS_H2 = importlib.util.find_spec("h2") is not None
_ORIGINAL_ASYNC_CLIENT = httpx.AsyncClient
_POOLED_BY_LOOP: WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncClient] = WeakKeyDictionary()


def _create_pooled_client() -> httpx.AsyncClient:
    return _ORIGINAL_ASYNC_CLIENT(
        limits=httpx.Limits(max_connections=50, max_keepalive_connections=20),
        http2=_HAS_H2,
        follow_redirects=True,
        timeout=15.0,
    )


@asynccontextmanager
async def borrow_async_client(
    client_cls: Any = None,
    *,
    timeout: float = 8.0,
    headers: Mapping[str, str] | None = None,
) -> AsyncIterator[httpx.AsyncClient]:
    """Yield a shared pooled AsyncClient in production, or fresh instance when monkeypatched in tests."""
    active_cls = client_cls or httpx.AsyncClient
    if active_cls is not _ORIGINAL_ASYNC_CLIENT or httpx.AsyncClient is not _ORIGINAL_ASYNC_CLIENT:
        kwargs: dict[str, Any] = {"timeout": timeout}
        if headers:
            kwargs["headers"] = dict(headers)
        async with active_cls(**kwargs) as temp_client:
            yield temp_client
        return

    loop = asyncio.get_running_loop()
    client = _POOLED_BY_LOOP.get(loop)
    if client is None or getattr(client, "is_closed", False):
        client = _create_pooled_client()
        _POOLED_BY_LOOP[loop] = client
    yield client


async def close_shared_async_clients() -> None:
    """Close any open pooled AsyncClient instances on application shutdown."""
    clients = list(_POOLED_BY_LOOP.values())
    _POOLED_BY_LOOP.clear()
    for client in clients:
        if not getattr(client, "is_closed", False):
            await client.aclose()
