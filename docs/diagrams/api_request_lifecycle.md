# API request lifecycle

```mermaid
flowchart LR
  Client["Flutter or React"] --> HTTP["HTTP request"]
  HTTP --> Middleware["CORS and SlowAPI middleware"]
  Middleware --> Route["Route and Pydantic validation"]
  Route --> Dependencies["DB session and auth dependencies"]
  Dependencies --> Handler["Route handler"]
  Handler --> Service["Service / engine adapter"]
  Service --> Database[("Database")]
  Service --> External["Optional external providers"]
  Service --> Serialize["Pydantic response"]
  Serialize --> Client
  Route -. "HTTP or validation exception" .-> HandlerError["JSON error handler"]
  HandlerError --> Client
```

The report endpoint is mounted outside `/api/v1`.
