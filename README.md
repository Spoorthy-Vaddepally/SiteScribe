# SiteScribe — Voice-First AI Sales Work Assistant

SiteScribe helps salespeople capture customer updates by voice, maintain one consolidated report per customer with immutable interaction history, manage tasks and scheduled activities, retrieve grounded customer knowledge, and generate daily intelligence briefings.

## Stack
- **Frontend**: React, Vite, TypeScript, Tailwind CSS, TanStack Query, Web Speech API (`SpeechRecognition` & `speechSynthesis`)
- **Backend**: Python FastAPI, SQLite (WAL mode + FTS5 full-text search), configurable LLM Adapter (`gemini`, `openai_compatible`, `mock`)

## Local Development

### 1. Backend (FastAPI + SQLite)
```powershell
cd backend
copy .env.example .env
# Optional: set LLM_PROVIDER=gemini or openai_compatible and LLM_API_KEY=...
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
```

### 2. Frontend (React + Vite)
```powershell
cd frontend
npm run dev
```
Open `http://127.0.0.1:5173`. Vite proxies `/api/*` requests to `http://127.0.0.1:8000`.

## Deploying with GitHub + Render (Single-App Docker)

1. Push this repository to GitHub (`main` branch). GitHub Actions (`.github/workflows/ci.yml`) automatically runs `pytest` and the Vite production build.
2. On [Render](https://render.com), click **New -> Blueprint** (or **New -> Web Service**), connect your GitHub repository, and deploy using `render.yaml` / `Dockerfile`.
3. When prompted by Render for `LLM_API_KEY`, enter your Gemini (or OpenAI-compatible) API key. Leave `LLM_PROVIDER=gemini` (or switch to `mock` if running without an external LLM key).
4. Once live on `https://<your-app>.onrender.com`, FastAPI serves both the compiled React frontend and `/api/v1/*` APIs from one HTTPS URL (so browser Web Speech voice recognition works directly).

> **Note on SQLite persistence on Render Free tier:** Render's free web service filesystem resets across redeploys/sleeps. Upgrade to a paid Render plan and attach a persistent disk mounted at `/app/backend/data` if you want SQLite records preserved across container restarts.

## Running Tests & Build Checks
```powershell
# Backend test suite
backend\.venv\Scripts\pytest.exe backend\tests -v

# Frontend TypeScript & production build
cd frontend && npm run build
```
