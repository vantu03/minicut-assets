# minicut-assets

Public asset catalogue and release packages for **MiniCut**.

## Endpoints

- **Effects manifest (JSON):**
  https://raw.githubusercontent.com/vantu03/minicut-assets/main/effects/manifest.json
- **Effect package archive (`<id>.zip`, rooted at `<id>/`):**
  https://github.com/vantu03/minicut-assets/releases/download/effects-v1.0.0/<id>.zip

## Package Structure

Each `<id>.zip` archive contains a single top-level `<id>/` directory preserving the package layout:

```text
<id>.zip
└── <id>/
    ├── effects.json
    ├── thumbnail.*
    ├── preview.*
    └── assets/...
```
