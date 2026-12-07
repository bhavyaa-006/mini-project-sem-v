import asyncio

import httpx

from safescan_engines.llm_client import (
    GEMINI_BASE_URL,
    GEMINI_FALLBACK_MODEL,
    GEMINI_FALLBACK_TIMEOUT_SECONDS,
    GEMINI_PRIMARY_MODEL,
    GEMINI_PRIMARY_TIMEOUT_SECONDS,
    build_provider_targets,
    post_chat_json_async,
)


def test_gemini_targets_are_fixed_and_optional():
    assert build_provider_targets() == []
    targets = build_provider_targets(gemini_api_key="google-test-key")
    assert [target.model for target in targets] == [
        GEMINI_PRIMARY_MODEL,
        GEMINI_FALLBACK_MODEL,
    ]
    assert [target.timeout_seconds for target in targets] == [
        GEMINI_PRIMARY_TIMEOUT_SECONDS,
        GEMINI_FALLBACK_TIMEOUT_SECONDS,
    ]
    assert all(target.base_url == GEMINI_BASE_URL for target in targets)


def test_gemini_fails_over_once_and_strips_json_fences():
    calls = []

    class MockAsyncClient:
        def __init__(self, timeout):
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def post(self, url, *, headers, json):
            calls.append((url, self.timeout, dict(json)))
            request = httpx.Request("POST", url)
            if len(calls) == 1:
                return httpx.Response(503, request=request)
            return httpx.Response(
                200,
                request=request,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": '```json\n{"ok": true}\n```',
                            }
                        }
                    ]
                },
            )

    async def run():
        return await post_chat_json_async(
            targets=build_provider_targets(gemini_api_key="google-test-key"),
            messages=[{"role": "user", "content": "Return JSON"}],
            http_client_cls=MockAsyncClient,
        )

    result = asyncio.run(run())
    assert result.parsed == {"ok": True}
    assert result.used_fallback is True
    assert len(calls) == 2
    assert [call[1] for call in calls] == [12.0, 10.0]
    assert all(call[0].startswith(GEMINI_BASE_URL) for call in calls)
    assert [call[2]["model"] for call in calls] == [
        GEMINI_PRIMARY_MODEL,
        GEMINI_FALLBACK_MODEL,
    ]
    assert all(call[2]["response_format"] == {"type": "json_object"} for call in calls)
