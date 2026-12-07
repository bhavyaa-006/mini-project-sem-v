# Database entity relationships

```mermaid
erDiagram
  USERS ||--o{ SCANS : owns
  PRODUCTS o|--o{ SCANS : identifies
  PRODUCTS ||--o{ INGREDIENTS : contains
  SCANS ||--o| RESULTS : has
  USERS {
    uuid id PK
    string email UK
    string role
    json dietary_preferences
    json allergies
    json ingredient_preferences
  }
  PRODUCTS {
    uuid id PK
    string barcode UK
    string category
    float health_score
    text off_data
  }
  INGREDIENTS {
    uuid id PK
    uuid product_id FK
    string name
    string hazard_level
  }
  HAZARD_INGREDIENTS {
    uuid id PK
    string name
    json aliases
    string category
    string hazard_level
  }
  SCANS {
    uuid id PK
    uuid user_id FK
    uuid product_id FK
    text product_snapshot_json
  }
  RESULTS {
    uuid id PK
    uuid scan_id FK, UK
    float health_score
    text report_json
    text extraction_snapshot_json
  }
```

`HAZARD_INGREDIENTS` is a master lookup table; the inspected model declares no direct foreign-key relationship from it to a product or ingredient.
