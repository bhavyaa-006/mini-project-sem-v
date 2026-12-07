# React frontend architecture

```mermaid
flowchart TD
  Entry["main.tsx"] --> App["App.tsx / BrowserRouter"]
  App --> Auth["AuthContext"]
  Auth --> Client["Axios API client"]
  App --> Guards["AdminRoute"]
  App --> Views["Search, history, profile, login, admin views"]
  Views --> Client
  Client --> API["FastAPI"]
  Admin["AdminView local state"] --> Mock["mockData.ts"]
  Admin -. "no persistence for UI CRUD" .-> Client
```

`AdminView` is a client-side mock for add/edit/delete; backend admin routes are a separate, narrower API.
