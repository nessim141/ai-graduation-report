# AI Graduation Presentation Generator

MVP for converting PDF/DOCX graduation reports into an editable 20-slide PowerPoint presentation.

## Technology

- Angular 20
- Python 3.12
- FastAPI
- PyMuPDF
- python-docx
- python-pptx
- Microsoft Foundry / Azure AI Inference
- Docker
- Azure Container Apps deployment target

## Local setup

1. Use Ubuntu WSL.
2. Install Node.js 22 and npm:
   `nvm install 22`
3. Create your private local settings file:
   `cp .env.example .env`
   Keep `.env` on your machine; it is ignored by Git and excluded from Docker build contexts.
4. Create the Python environment:
   `cd backend && python3 -m venv .venv && source .venv/bin/activate`
5. Install Python dependencies:
   `pip install -r requirements.txt`
6. Install Angular dependencies:
   `cd frontend/graduation-ui && npm install`
7. Start FastAPI:
   `cd backend && uvicorn app.main:app --reload --port 8000`
8. Start Angular:
   `cd frontend/graduation-ui && npm start`

The Angular start/build scripts read public frontend settings from the repository-root `.env` and generate an ignored runtime config file. The same browser-visible values can be supplied as `APP_*` environment variables to the frontend container.

Open `http://localhost:4200`.

## Authentication

Local development uses `AUTH_REQUIRED=false` in `.env`. Set up login client IDs in the `APP_*` variables in `.env`; frontend runtime settings are public browser configuration, not secrets.

For Azure deployment:

1. Register an API app in Microsoft Entra ID.
2. Register a separate SPA app for Angular.
3. Expose an API scope named `access_as_user`.
4. Grant the SPA app permission to call the API scope.
5. Set `AUTH_REQUIRED=true`, `AZURE_TENANT_ID`, `AZURE_API_CLIENT_ID`, and `CORS_ORIGINS` on the backend Container App.
6. Set `APP_API_URL`, `APP_MSAL_CLIENT_ID`, `APP_TENANT_ID`, `APP_API_SCOPE`, and `APP_GOOGLE_CLIENT_ID` on the frontend Container App.
7. Use managed identity for Azure service access. Store any unavoidable production secrets in Azure Key Vault and reference them from Container Apps; do not put production secrets in `.env`, frontend settings, Docker build args, or images.
8. Do not expose the backend publicly unless HTTPS and authentication are enabled.

### Google sign-in

1. Create a Google OAuth 2.0 **Web application** client in Google Cloud Console.
2. Add the deployed frontend origin (for example `https://your-app.azurecontainerapps.io`) to **Authorized JavaScript origins**. Add `http://localhost:4200` for local testing.
3. Configure the public client ID as `APP_GOOGLE_CLIENT_ID` in the frontend Container App and `GOOGLE_CLIENT_ID` in the backend Container App.
4. Google Identity Services signs users in in the browser. The backend verifies the signed Google ID token, issuer, audience and verified email before accepting API requests.
5. Keep `AUTH_REQUIRED=true` for a deployment. Do not put a Google client secret in the frontend; this flow uses a public client ID only.
