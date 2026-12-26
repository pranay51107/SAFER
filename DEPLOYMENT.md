# SAFER Native Authentication and Deployment

## Authentication

SAFER uses native email/password authentication in FastAPI and MongoDB Atlas.
Passwords are hashed with Argon2. Access tokens are short-lived HS256 JWTs.

Required backend environment variables:

```text
SAFER_JWT_SECRET=<at-least-32-random-characters>
SAFER_ACCESS_TOKEN_MINUTES=30
SAFER_ADMIN_BOOTSTRAP_TOKEN=<one-time-random-token>
SAFER_LOGIN_MAX_ATTEMPTS=5
SAFER_LOGIN_LOCKOUT_MINUTES=15
SAFER_API_MONGODB_ENABLED=true
MONGODB_URI=<mongodb-srv-uri>
MONGODB_DATABASE=safer_db
```

Never place `SAFER_JWT_SECRET` or `SAFER_ADMIN_BOOTSTRAP_TOKEN` in Vite variables,
frontend source, Docker build arguments, or version control.

## Local startup

Create or preserve the ignored root `.env`, then start:

```powershell
python -m uvicorn backend.api.app:app --env-file .env --host 127.0.0.1 --port 8000
```

In a second terminal:

```powershell
cd frontend/web
npm.cmd run dev
```

Frontend: `http://127.0.0.1:5173`

Health: `http://127.0.0.1:8000/healthz`

Readiness: `http://127.0.0.1:8000/readyz`

## Administrator bootstrap

The first administrator is created with `POST /api/v1/auth/bootstrap-admin`.
The request requires the private `SAFER_ADMIN_BOOTSTRAP_TOKEN` and a chosen
email, password, and organization ID. Bootstrap is rejected after an active
administrator exists.

Example request shape:

```json
{
  "bootstrap_token": "<backend-bootstrap-secret>",
  "email": "admin@example.org",
  "password": "<strong-password>",
  "organization_id": "organization-id"
}
```

Do not send the bootstrap token to the frontend or browser.

## Account invitation

Administrators can invite non-administrator users through
`POST /api/v1/admin/users/invitations`.

The response contains a one-time invitation token. The token is stored as a
SHA-256 hash in `safer_api_users`. The invited user submits it with the matching
email and a strong password to `POST /api/v1/auth/register`.

Invitations do not send email. Integrate an approved email delivery system if
email delivery is required for production operations.

## Password reset

Administrators can request a native password setup/reset token through
`POST /api/v1/admin/users/{user_id}/password-reset`.
The account is moved to `invited` status until registration activates it with
a strong password.

## MongoDB

The application uses the existing `safer_db` database and API collections:

- `safer_api_users`
- `safer_api_runs`
- `safer_api_audit`

MongoDB is not reset or rewritten during authentication setup.

Use an Atlas database user with the minimum required privileges on `safer_db`.
Restrict network access to the application network.

The API selects the database named by `MONGODB_DATABASE`, regardless of the
database path in `MONGODB_URI`. For credentialed `mongodb+srv://` Atlas URIs,
the API uses `authSource=admin` when the URI does not specify an authentication
source; an explicit URI `authSource` is preserved.

## Security notes

- Access tokens are short-lived and bearer-authenticated.
- Logout revokes the current token in process memory.
- Tokens remain short-lived; for multiple API replicas, add a shared revocation
  store before relying on immediate logout across replicas.
- Login attempts are rate-limited in memory.
- Distributed rate limiting also requires a shared store.
- Administrator registration is blocked by role rules.
- Frontend role checks do not replace FastAPI permission checks.
- Organization and run ownership filters remain mandatory for run access.

## Production

Production must use HTTPS, a strong JWT secret, restricted CORS origins,
restricted MongoDB network access, structured logging, backups and a reverse
proxy rate limit appropriate to the deployment. Docker deployment is not part
of the current local development workflow.
