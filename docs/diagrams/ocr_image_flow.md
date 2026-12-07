# OCR and image-processing flow

```mermaid
flowchart TD
  Upload["1 to 4 multipart image panels"] --> Limits["Rate, count and byte checks"]
  Limits --> Decode["Pillow verify, EXIF orientation, RGB JPEG normalization"]
  Decode --> Panels["Vision preparation: resize and overlapping tiles"]
  Panels --> Model{"Vision provider configured and usable?"}
  Model -->|"Yes"| Structured["Structured product/label extraction"]
  Model -->|"No or failure"| LocalOCR["Tesseract OCR and preprocessing variants"]
  LocalOCR --> Parse["Regex / field extraction"]
  Structured --> Merge["Merge fields, confidence, provenance and conflicts"]
  Parse --> Merge
  Merge --> Quality{"Image/extraction adequate?"}
  Quality -->|"No"| Retake["HTTP 422 retake_photo guidance"]
  Quality -->|"Yes"| Analysis["Analysis and persistence"]
```
