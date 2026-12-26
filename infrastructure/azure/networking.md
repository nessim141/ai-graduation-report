# Azure networking

- Keep report and output containers private and expose the web application only over HTTPS when deployed.
- Configure FastAPI CORS with the exact deployed Angular origin using `CORS_ORIGINS`.
- Restrict administrative endpoints and Azure resource management to authorized Entra identities.
- Prefer private endpoints and restricted inbound access when supported by the selected Azure service tier and student quota.
- For local development, the API permits `http://localhost:4200`; do not use that origin in production.
