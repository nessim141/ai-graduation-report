# Azure access control

- Use Microsoft Entra authentication and managed identities for backend-to-Azure access.
- Grant the backend identity only the required data-plane roles for its Storage, Foundry, and Search tasks.
- Keep Storage containers private; do not enable anonymous blob access.
- Give developers least-privilege access through Entra groups and scoped RBAC assignments.
- Store unavoidable service credentials in Key Vault or platform-managed settings, not repository files, frontend configuration, Docker build args, or images.
- Keep Google OAuth and Entra SPA client IDs in public frontend runtime configuration; never put client secrets in the browser.
