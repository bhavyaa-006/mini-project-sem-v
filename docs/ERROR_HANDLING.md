# Error handling

## API-wide behavior

`backend/app/main.py` maps common FastAPI errors to JSON bodies with `detail` and `code`:

| HTTP | Typical code | Notes |
|---|---|---|
| 400 | `bad_request` | E.g. duplicate registration |
| 401 | `unauthorized` | Missing/invalid token or invalid credentials |
| 403 | `forbidden` | Authenticated but not authorized as admin |
| 404 | `not_found` | Missing product/scan/result |
| 422 | `validation_error` | Schema or request validation error |
| 429 | `rate_limit_exceeded` | SlowAPI or per-user custom limiter |
| 500 | `internal_server_error` | Unhandled exception is logged server-side; generic body returned |

Validation errors intentionally use a generic body rather than returning raw validation internals. Some route-specific `HTTPException` messages are retained as the `detail`.

## Special response paths

- **Retake photo:** scan upload can return HTTP 422 structured as `code: "retake_photo"`, `status`, `detail`, a reason (`blurry`, `glare`, `cut_off`, `label_not_visible`, `too_dark`, or `unreadable`), `reasons`, `guidance`, and optional `panel_index`. This differs from a generic validation error.
- **Ambiguous search:** name analysis may return HTTP 200 with `resolution_status: "ambiguous"` and candidate records. This is not a transport failure and does not contain a resolved score.
- **Insufficient data:** a successful response may have null scores and `score_status: "insufficient_data"`; clients should present the status instead of substituting zero.
- **Alternatives timeout:** `GET /api/v1/alternatives/{product_id}` can return 504. Rate limits return 429.
- **Health check:** database failure returns 503.

## Client behavior

- Flutter wraps network calls through `apiCall` and maps failures to `ApiException`; its auth interceptor clears stored credentials on 401.
- React uses Axios from `frontend/src/api/client.ts`; views maintain loading/error state. The search and profile views should be checked when changing error payloads because they interpret selected response fields.
- Optional ingredient-discovery code in the analyze route can fall back to no enrichment if that sub-operation fails; the main analysis can continue with less data.

## Debugging sequence

1. Confirm the request URL and required auth header.
2. Read HTTP status and JSON `code`/`detail`; for successful analysis also inspect status/confidence/provenance fields.
3. Check backend logs for route timing and scan stage records. Do not log secrets or raw sensitive content.
4. Verify database connectivity with `/api/v1/health/`.
5. For scans, confirm image count, server byte limit, image decodability, provider credentials, and Tesseract installation.

See [troubleshooting](TROUBLESHOOTING.md) for environment-specific checks.
