# Deployment architecture

```mermaid
flowchart LR
  Developer["Developer workstation"] -->|Docker build context: repository root| Image["Root backend Docker image"]
  Image --> Render["Render service (documented target)"]
  Render --> Neon[("Neon PostgreSQL (documented target)")]
  Render --> Providers["Configured catalog, search and model APIs"]
  Browser["Web browser"] --> Vercel["Vercel web hosting (documented target)"]
  Vercel --> Render
  Android["Android device / APK"] --> Render
  Render -. "ephemeral unless persistent storage configured" .-> Files["Uploads and generated PDFs"]
```

Hosting names are taken from checked-in project deployment docs; no live deployment was inspected.
