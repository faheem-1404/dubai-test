# Netlify deployment

The Vite frontend builds with `npm run build` and publishes from `frontend/dist`.

The review application also needs the Python FastAPI service. Its PDF processing and English OCR model live in the backend. The bundled model is `backend/ocr_data/eng.traineddata`. Optional question drafting uses Ollama.

A Netlify static deployment needs a separately hosted API and an /api proxy to that service. Configure a Netlify redirect from /api/* to the API origin before the SPA fallback. The existing local SQLite and file storage require a persistent disk on the backend host. Ollama must be reachable from that host to enable question drafting.

The current backend is a local prototype without authentication. Add authentication and project authorization before exposing real project documents publicly. The backend currently restricts browser write origins to localhost, so configure the deployed frontend origin on the backend before connecting it.
Set PLOTLINE_API_ORIGIN in Netlify to the HTTPS origin of the hosted API. Set PLOTLINE_WEB_ORIGIN on the API to the exact Netlify site origin. The build script creates the API proxy and requires Python on the build image. Host the API with persistent storage and configure Ollama on that host for AI drafts.
