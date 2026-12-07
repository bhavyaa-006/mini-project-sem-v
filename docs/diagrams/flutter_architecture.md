# Flutter application architecture

```mermaid
flowchart TD
  Main["main.dart"] --> Scope["Riverpod ProviderScope"]
  Scope --> App["SafeScanApp"]
  App --> Router["GoRouter and auth redirects"]
  Router --> Screens["Feature screens"]
  Screens --> Providers["Riverpod feature providers"]
  Providers --> Repositories["Feature repositories"]
  Repositories --> Dio["Dio client"]
  Dio --> Interceptor["Bearer token interceptor"]
  Interceptor --> Storage["Flutter secure storage"]
  Dio --> API["FastAPI endpoints"]
  Screens --> Shared["Shared widgets and theme"]
```

Feature groups include auth, home, scan, result, alternatives, history, profile, and report.
