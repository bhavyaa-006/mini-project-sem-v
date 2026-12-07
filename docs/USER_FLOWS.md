# User flows

The sequences below summarize inspected code paths. Screens may contain additional states not covered here.

## Flutter startup and sign-in

1. `app/lib/main.dart` launches `SafeScanApp` inside Riverpod `ProviderScope`.
2. `app/lib/app.dart` watches `appRouterProvider`.
3. GoRouter begins at splash and observes `authProvider`; signed-out users are redirected from protected paths to login.
4. `ApiAuthRepository` posts credentials to `/api/v1/auth/login` or registration to `/api/v1/auth/register`.
5. On success, access token and user JSON are saved using secure storage. Dio attaches the bearer token; a 401 clears saved session data and publishes an auth-expired event.

## Flutter barcode flow

1. Scan hub → `BarcodeScannerScreen` powered by `mobile_scanner`.
2. `BarcodeScanNotifier` debounces a detected value before processing.
3. `RealProductLookupRepository.lookupByBarcode` tries `GET /api/v1/products/{barcode}`; a 404 is tolerated so it can still submit `POST /api/v1/analyze/`.
4. The analyze response is parsed as `ScanResult` and routed to `ResultScreen`.
5. Result actions can open ingredients, alternatives, saved report, or submit a legal-field confirmation.

## Flutter label flow

1. Scan hub → label capture camera/gallery picker.
2. `LabelScanNotifier` validates selected images, enforces a 4-panel cap and 15 MiB client-side file cap, then exposes processing state.
3. Repository creates a multipart form with `files` entries and optional `category`, `barcode`, and `product_name`; it posts to `/api/v1/scan/upload`.
4. Backend has its own 10 MiB default per-upload cap, converts acceptable uploads to JPEG, invokes vision/OCR extraction, resolves product/enrichment data and persists the analysis.
5. Structured retake-photo responses should lead to recapture; success opens the result. Additional panels can be sent with an existing `scan_id`.

## Web analysis flow

1. `App.tsx` selects product analysis/search view.
2. Search input is checked for authentication before API requests. If authenticated, `api/client.ts` sends name/barcode analysis; image capture also calls the authenticated scan route.
3. Ambiguous name lookup returns candidate identities. Selecting a candidate submits it with the next search request.
4. The view renders score, ingredient/legal details and alternatives from mapped API data. Missing/insufficient values remain distinguishable.

## History, profile, and report

- Both clients request `/api/v1/history/`; backend scopes scans to the current user. Web history passes page and limit; Flutter currently calls without query parameters and receives the default page.
- Profile reads/writes `/api/v1/user/profile`. Backend can persist name, skin type, dietary preferences, allergies, and ingredient preferences; individual client payloads differ.
- Report screen calls authenticated `GET /report/{scan_id}/pdf`; backend checks scan ownership and returns a PDF file.
- History deletion is per scan or all current-user scans. Backend deletes related result rows and attempts to clean uploaded images and generated PDF files under configured roots.

See [API reference](API_REFERENCE.md) for routes and [data flow](DATA_FLOW.md) for persistence boundaries.
