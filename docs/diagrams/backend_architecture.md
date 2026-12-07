# Backend architecture

```mermaid
flowchart TD
  ASGI["Uvicorn"] --> Main["FastAPI app / middleware"]
  Main --> Routes["API routers"]
  Routes --> Deps["Auth, DB, admin dependencies"]
  Routes --> Services["Application services"]
  Services --> Adapter["EngineAdapter"]
  Services --> Models["SQLAlchemy models"]
  Adapter --> Engines["safescan_engines"]
  Services --> DB["SessionLocal / PostgreSQL"]
  Routes --> Report["Report service"]
  Report --> PDF["ReportLab"]
  Services --> External["Catalog, web and model providers"]
```

Most routers are mounted under `/api/v1`; the report router uses `/report`.
