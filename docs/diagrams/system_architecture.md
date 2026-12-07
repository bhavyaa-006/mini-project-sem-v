# Overall system architecture

```mermaid
flowchart LR
  Flutter["Flutter Android client"] -->|"REST / JSON / multipart"| FastAPI["FastAPI API"]
  React["React web client"] -->|"REST / JSON / multipart"| FastAPI
  FastAPI --> Postgres[("PostgreSQL")]
  FastAPI --> Engines["safescan_engines package"]
  FastAPI --> Catalog["OFF / OBF / OPF"]
  Engines --> Vision["Groq / Cloudflare vision and LLM"]
  Engines --> Search["Tavily / Serper / ddgs"]
  FastAPI --> Reports["PDF report service"]
```

Provider use is configuration-dependent. This shows code integration boundaries, not guaranteed provider availability.
