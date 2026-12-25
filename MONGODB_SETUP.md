# Local MongoDB Setup

SAFER uses MongoDB Community Server with the local URI
`mongodb://localhost:27017/` and database `safer_db`.

Copy `.env.example` to `.env` for local configuration:

```powershell
Copy-Item .env.example .env
```

## Enable persistence

```text
MONGODB_URI=mongodb://localhost:27017/
MONGODB_DATABASE=safer_db
SAFER_PERSISTENCE_ENABLED=true
SAFER_MONGODB_TIMEOUT_MS=1500
```

The application initializes the `agents`, `observations`, `evidence`,
`validations`, `trust_history`, `network_events`, `decisions`, and `experiments`
collections with bounded read/write operations.

## Disable persistence

Set `SAFER_PERSISTENCE_ENABLED=false`. SAFER does not attempt to connect and all
simulations remain in memory.

## Windows MongoDB service

After installation, MongoDB Community Server normally runs as a Windows service:

```powershell
Start-Service MongoDB
Stop-Service MongoDB
Get-Service MongoDB
```

Use MongoDB Compass to connect to `mongodb://localhost:27017/` and inspect
database `safer_db`.

If MongoDB is unavailable, SAFER logs a warning and continues. Dashboard HTTP
startup does not depend on database availability.

## Web API data

The FastAPI application uses the same configured database only when
`SAFER_API_MONGODB_ENABLED=true`. It creates and uses separate
`safer_api_users`, `safer_api_runs`, and `safer_api_audit` collections; it does
not assign owners to, migrate, or rewrite existing simulation records. API
readiness remains unavailable until its MongoDB connection and native JWT
authentication secret are configured.

See [DEPLOYMENT.md](./DEPLOYMENT.md) for Atlas access controls and API account
bootstrap requirements.
