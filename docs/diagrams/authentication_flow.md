# Authentication flow

```mermaid
sequenceDiagram
  participant Client
  participant API as FastAPI
  participant DB as PostgreSQL
  Client->>API: POST /auth/register or /auth/login
  API->>DB: Find user / persist hashed password
  DB-->>API: User record
  API-->>Client: access_token + user
  Client->>Client: Store token
  Client->>API: Protected request with Bearer token
  API->>API: Decode JWT and validate expiry
  API->>DB: Resolve active user by sub
  DB-->>API: Current user
  API-->>Client: Protected resource or 401
```

Admin paths additionally check role and configured admin email.
