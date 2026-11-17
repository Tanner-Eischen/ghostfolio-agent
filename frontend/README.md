# Ghostfolio Agent frontend

React and TypeScript client for the FastAPI backend. See the root [README](../README.md) for server setup.

## Local development

```sh
npm ci
npm run dev
```

Vite serves the app on port 5173 and proxies `/api` to `http://localhost:8002`. The production Nginx container uses `BACKEND_URL` at startup.

The backend must have `API_ACCESS_TOKEN` configured. Enter that token on the sign-in screen; never put it in a `VITE_*` variable or compiled frontend asset. The token is retained in this tab's session storage (or memory if storage is unavailable). Sign out removes it and unmounts the private application. A rejected authenticated request also signs the tab out. Use HTTPS outside local development.

This is a single-owner application: everyone with the server token has the same access. User/developer mode changes the interface, not authorization.

## Verification

```sh
npm test
npm run lint
npm run build
npm audit --audit-level=moderate
```

Vitest runs component and API-client tests with a simulated jsdom document; it does not launch or operate a browser. Tests cover safe message rendering, stale chat/history responses, sign-in and credential invalidation, verification warnings, and detailed evaluation evidence. Backend/live-provider tests are run separately.

The nested `minimatch` override keeps TypeScript ESLint's transitive dependency above its audited vulnerable range. Reassess the override when upstream updates its dependency constraint.
