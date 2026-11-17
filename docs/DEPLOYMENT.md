# Railway deployment

Ghostfolio Agent runs as two Railway services connected to the same GitHub repository.

| Service | Dockerfile | Health check |
| --- | --- | --- |
| `backend` | `Dockerfile.backend` | `/health` |
| `frontend` | `Dockerfile.frontend` | `/health` |

## Create the backend

1. Create a Railway project from `Tanner-Eischen/ghostfolio-agent`.
2. Name the first service `backend`.
3. Set its Dockerfile path to `Dockerfile.backend`.
4. Set its health-check path to `/health`.
5. Add `OPENAI_API_KEY`, a random `API_ACCESS_TOKEN` of at least 32 characters, and the optional variables you use from `.env.example`. Generate the token with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
6. Set `USE_MOCK_DATA=true` unless the service has a Ghostfolio URL and access token.
7. Generate a public domain if you want to use `/docs` or `/health` outside Railway.

## Create the frontend

1. Add a second service from the same repository and name it `frontend`.
2. Set its Dockerfile path to `Dockerfile.frontend`.
3. Set its health-check path to `/health`.
4. Set `BACKEND_URL` to `http://${{backend.RAILWAY_PRIVATE_DOMAIN}}:${{backend.PORT}}`.
5. Generate a public domain for the frontend.

Enter the owner token in the frontend sign-in form. It is retained only for the
current tab. Never inject it into frontend build variables. All protected requests
carry a bearer token; `/health` remains public for platform checks. API documentation
also requires the bearer header. CORS is not authentication.

Use one backend worker for this single-owner application: rate limits and session
locks are process-local. Persist `/app/data` on a volume to retain conversations and
settings. Do not use the same deployment for unrelated owners.

Leave `REPO_ALLOWED_ROOTS` empty to disable server-local attachment. Enable only
specific directories containing repositories the owner is authorized to inspect.
Leave generated tool execution disabled unless the backend can reach a dedicated
Docker daemon and the sandbox image has been built. Never fall back to executing
generated Python directly on the backend. See `AUDIT_FIXES_2026-11-16.md`.

`BACKEND_URL` is substituted into the Nginx configuration when the frontend container starts. A new backend domain therefore does not require a frontend rebuild.

## CORS

Set the backend `CORS_ORIGINS` variable to the frontend public URL. Use a comma-separated list if you have more than one trusted frontend.

## Verify the deployment

1. Open the backend `/health` route. Confirm that it returns `status: healthy`.
2. Open the frontend `/health` route. Confirm that it returns `OK`.
3. Load the frontend and confirm that its health request succeeds.
4. Sign in using the owner token, then send one chat request with mock data.
5. Review both service logs for startup errors and failed health checks.

Do not put `OPENAI_API_KEY`, `GHOSTFOLIO_ACCESS_TOKEN`, or `API_ACCESS_TOKEN` in frontend variables.
