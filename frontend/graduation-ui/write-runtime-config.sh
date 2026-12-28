#!/bin/sh
set -eu

escape_json() {
  printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g; :a;N;$!ba;s/\n/\\n/g'
}

api_url=$(escape_json "${APP_API_URL:-http://localhost:8000}")
msal_client_id=$(escape_json "${APP_MSAL_CLIENT_ID:-}")
tenant_id=$(escape_json "${APP_TENANT_ID:-}")
api_scope=$(escape_json "${APP_API_SCOPE:-}")
google_client_id=$(escape_json "${APP_GOOGLE_CLIENT_ID:-}")

printf 'window.__APP_CONFIG__ = {"apiUrl":"%s","msalClientId":"%s","tenantId":"%s","apiScope":"%s","googleClientId":"%s"};\n' \
  "$api_url" "$msal_client_id" "$tenant_id" "$api_scope" "$google_client_id" \
  > /usr/share/nginx/html/assets/runtime-config.js
  
OUTPUT_DIR="${OUTPUT_DIR:-dist/graduation-ui/browser}"

mkdir -p "$OUTPUT_DIR/assets"

printf 'window.__APP_CONFIG__ = {"apiUrl":"%s","msalClientId":"%s","tenantId":"%s","apiScope":"%s","googleClientId":"%s"};\n' \
  "$api_url" "$msal_client_id" "$tenant_id" "$api_scope" "$google_client_id" \
  > "$OUTPUT_DIR/assets/runtime-config.js"