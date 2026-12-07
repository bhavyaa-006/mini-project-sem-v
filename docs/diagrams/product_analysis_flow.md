# Product analysis flow

```mermaid
flowchart TD
  Start["Barcode, product name, or label photo"] --> Auth["Authenticate request"]
  Auth --> Resolve{"Input type"}
  Resolve -->|"Barcode"| Cache["Hot cache and database"]
  Cache --> Catalog["OFF / OBF / OPF lookup"]
  Catalog --> Enrich["Optional web/model enrichment"]
  Resolve -->|"Name"| NameSearch["Name search and candidate resolution"]
  NameSearch --> Ambiguous{"Identity ambiguous?"}
  Ambiguous -->|"Yes"| Candidate["Return candidates without resolved score"]
  Ambiguous -->|"No"| Normalize["Build normalized product"]
  Resolve -->|"Photo"| OCR["Vision extraction and OCR fallback"]
  OCR --> Normalize
  Enrich --> Normalize
  Normalize --> Classify["Classify food or cosmetics"]
  Classify --> Score["Score, ingredient and personal checks"]
  Score --> Compliance["Legal Metrology evaluation"]
  Compliance --> Persist["Persist scan/result snapshots"]
  Persist --> Response["ProductAnalysisResponse"]
```
