# Pyrex Frontend (React + Vite + TypeScript + Tailwind v4)

Interactive RPG Python learning frontend for **Pyrex**.

## Highlights

- **9-World Adventure Roadmap**: Winding SVG path with interactive lesson nodes, Star Milestones, and Pip the spiritual owl (`src/pages/CurriculumPage.tsx`, `src/components/roadmap/`).
- **CodeMirror 6 Python IDE**: Auto-closing brackets/quotes (`() [] {} "" ''`), Python 3 syntax highlighting, bracket matching, 4-space colon auto-indentation, autocomplete, `Ctrl+Enter` run, `Ctrl+/` comments, and accessible copy button (`src/components/PythonCodeEditor.tsx`).
- **Inline Source PDF Preview**: Powered by `pdfjs-dist` with zoom controls, download, Skip Theory, and real-time scroll-tracking reading progress (`src/components/ModulePdfPreview.tsx`, `src/components/StudyMaterialReader.tsx`).
- **Dual Theme**: Midnight Cosmic Dark Mode (`#000018`) & Minecraft Sky-Blue Light Mode with 3D blocky voxel clouds and a square pixel sun (`src/components/AnimatedPixelBackdrop.tsx`, `src/components/PixelCloudDecor.tsx`).

## Local Setup

```bash
npm install
npm run dev
```

Runs on `http://localhost:5173/` and proxies `/api` requests to FastAPI on `http://127.0.0.1:8000`.

## Scripts

```bash
npm run build      # TypeScript check (tsc -b) + Vite production bundle
npm run lint       # Oxlint static analysis
npm run test:divs  # Headless Chrome layout, WCAG AA contrast, cloud & CodeMirror IDE audit
```
