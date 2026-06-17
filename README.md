# Label Vectorizer

Label Vectorizer 是一个面向标签印刷、广告制作和图形整理场景的 Web MVP。

当前主功能是把用户上传的 JPG / JPEG / PNG 位图转换为可在 Adobe Illustrator 中打开和二次编辑的 SVG 文件，并提供 PNG 预览、PDF 导出和历史任务查看能力。项目当前处于 MVP 测试阶段，计划将前端部署到 Vercel，后端部署到 Render，主域名作为个人网站，工具页面放在 `/vector`。

## Project Structure

```text
label-vectorizer/
├── frontend/          # React + Vite frontend
├── backend/           # FastAPI backend
├── samples/           # sample images for local testing
├── outputs/           # generated reports, ignored by Git except .gitkeep
├── docker-compose.yml
├── README.md
└── .gitignore
```

## Current Features

- Personal homepage at `/`
- Bitmap-to-vector tool page at `/vector`
- Upload JPG / JPEG / PNG images
- Save original images locally on the backend
- Generate editable SVG paths
- Black and white Logo / icon vectorization
- Flat color Logo / icon vectorization
- Preview original image and SVG result
- PNG preview fallback
- PDF export
- Download SVG / PNG / PDF
- Local task history, reopen results, delete tasks
- Basic warnings for low resolution, too many details, and unsuitable images

## Suitable Images

- Black and white Logos
- Black and white icons
- Color Logos
- Color icons
- Simple line art
- Flat graphics with a small number of colors

## Not Recommended

- Complex photos
- Gradients and complex shadows
- QR codes
- Barcodes
- Large amounts of small text
- Images requiring exact font/layout restoration

## Local Development

### Backend

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Health check:

```text
http://localhost:8000/health
```

API docs:

```text
http://localhost:8000/docs
```

### Frontend

```bash
cd frontend
npm install
copy .env.example .env
npm run dev -- --host 127.0.0.1 --port 5173
```

Open:

```text
http://localhost:5173
http://localhost:5173/vector
```

On macOS/Linux, use:

```bash
cp .env.example .env
```

## Environment Variables

### Frontend

`frontend/.env.example`

```env
VITE_API_BASE_URL=http://localhost:8000
```

`VITE_API_BASE_URL` is the backend API base URL. The frontend reads it through `import.meta.env.VITE_API_BASE_URL`.

### Backend

`backend/.env.example`

```env
STORAGE_DIR=./app/storage
DATABASE_PATH=./app/storage/label_vectorizer.db
OCR_ENABLED=true
TESSERACT_CMD=
```

The backend works without these variables in local development because defaults are defined in `backend/app/utils/config.py`. Configure them on the deployment platform when needed.

## Backend Requirements

Backend dependencies are listed in `backend/requirements.txt`, including:

- FastAPI
- Uvicorn
- python-multipart
- Pillow
- OpenCV headless
- NumPy
- CairoSVG
- pytesseract
- pytest / httpx for tests

## Storage

Runtime files are stored under:

```text
backend/app/storage/
├── originals/
├── processed/
├── previews/
└── results/
```

These directories are kept with `.gitkeep`, but generated files, uploaded user images, previews, results, and the local SQLite database are ignored by Git.

## Deployment Plan

Not deployed yet.

Planned deployment:

- Frontend: Vercel
- Backend: Render
- Personal website homepage: `/`
- Vectorizer tool page: `/vector`

### Deploy Frontend to Vercel

When importing this GitHub repository into Vercel, deploy only the frontend app:

```text
Root Directory: frontend
Framework Preset: Vite
Build Command: npm run build
Output Directory: dist
Install Command: npm install
```

Set this Vercel environment variable:

```env
VITE_API_BASE_URL=https://your-render-backend-url
```

`frontend/vercel.json` keeps direct visits to `/`, `/vector`, `/history`, and `/result/{task_id}` working as a single-page React app.

### Deploy Backend to Render

Create a Render Web Service from this repository and deploy the `backend` directory.

Recommended Render settings:

```text
Root Directory: backend
Runtime: Python 3
Build Command: pip install -r requirements.txt
Start Command: uvicorn app.main:app --host 0.0.0.0 --port $PORT
Health Check Path: /health
```

Local start command:

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Set backend environment variables from `backend/.env.example`.

For Render, recommended values are:

```env
ALLOWED_ORIGINS=http://localhost:5173,https://your-vercel-frontend.vercel.app
STORAGE_DIR=/tmp/storage
DATABASE_PATH=/tmp/storage/label_vectorizer.db
OCR_ENABLED=false
TESSERACT_CMD=
```

`/tmp/storage` is simple for MVP testing, but files may be ephemeral on hosted platforms. Use persistent disk storage for production usage if users need historical files to survive restarts.

## Tests

Backend:

```bash
cd backend
.venv\Scripts\activate
pytest
```

Frontend build:

```bash
cd frontend
npm run build
```

Frontend static UI check:

```bash
cd frontend
npm run test:ui
```

## GitHub Upload Notes

Before committing, check:

- No `.env` files are included
- No user uploads are included
- No generated SVG / PDF / PNG results are included
- No local SQLite database is included
- No `node_modules/`, `dist/`, `.venv/`, caches, or logs are included

This repository is ready to be used as a local MVP codebase and as a starting point for later Vercel + Render deployment.
