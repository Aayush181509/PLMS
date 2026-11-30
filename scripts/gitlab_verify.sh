#!/usr/bin/env bash
# GitLab Configuration Verification Script
# Verifies that GitLab is configured correctly for PLMS SSO.

set -euo pipefail

GITLAB_URL="${GITLAB_URL:-http://gitlab.localtest.me:8929}"
ROOT_TOKEN="${GITLAB_ROOT_TOKEN}"
GROUP_ID="${GITLAB_GROUP_ID}"

if [[ -z "$ROOT_TOKEN" ]]; then
    echo "ERROR: GITLAB_ROOT_TOKEN must be set (run gitlab_bootstrap.sh first or set in env)"
    exit 1
fi

echo "=== GitLab Configuration Verification ==="
echo "GitLab URL: $GITLAB_URL"
echo ""

# Helper function for API calls
api_get() {
    curl -sf -H "Authorization: Bearer $ROOT_TOKEN" "$GITLAB_URL/api/v4$1"
}

FAILED=0

check() {
    local name="$1"
    local cmd="$2"
    local expected="$3"
    
    echo -n "Checking $name... "
    if eval "$cmd" >/dev/null 2>&1; then
        echo "✓ PASS"
    else
        echo "✗ FAIL"
        FAILED=1
    fi
}

# 1. Sign-up disabled
echo "--- Authentication Settings ---"
check "Sign-up disabled" \
    'api_get "/application/settings" | jq -e ".signup_enabled == false"' \
    "false"

# 2. Private-only visibility
echo ""
echo "--- Visibility Settings ---"
check "Default project visibility is private" \
    'api_get "/application/settings" | jq -e ".default_project_visibility == \"private\""' \
    "private"

check "Public visibility restricted" \
    'api_get "/application/settings" | jq -e ".restricted_visibility_levels | index(\"public\")"' \
    "contains public"

check "Internal visibility restricted" \
    'api_get "/application/settings" | jq -e ".restricted_visibility_levels | index(\"internal\")"' \
    "contains internal"

# 3. OIDC Provider configured
echo ""
echo "--- OIDC Provider ---"
check "OIDC provider 'openid_connect' exists" \
    'api_get "/application/settings" | jq -e ".omniauth_providers[] | select(.name == \"openid_connect\")"' \
    "exists"

check "OIDC auto sign-in enabled" \
    'api_get "/application/settings" | jq -e ".omniauth_auto_sign_in_with_provider == \"openid_connect\""' \
    "openid_connect"

check "OIDC auto link user enabled" \
    'api_get "/application/settings" | jq -e ".omniauth_auto_link_user | index(\"openid_connect\")"' \
    "contains openid_connect"

check "OIDC allow single sign-on enabled" \
    'api_get "/application/settings" | jq -e ".omniauth_allow_single_sign_on | index(\"openid_connect\")"' \
    "contains openid_connect"

# 4. Session duration ~8h (28800 seconds)
echo ""
echo "--- Session Settings ---"
check "Session expire delay ~8h (28800s)" \
    'api_get "/application/settings" | jq -e ".session_expire_delay == 28800"' \
    "28800"

# 5. Anonymous project access shows no content
echo ""
echo "--- Anonymous Access ---"
check "Anonymous users cannot see projects" \
    'curl -sf "$GITLAB_URL/explore/projects" | grep -q "Sign in" || curl -sf "$GITLAB_URL/explore/projects" | grep -q "register"' \
    "redirects to sign-in"

# 6. Role groups exist
if [[ -n "$GROUP_ID" && "$GROUP_ID" != "0" ]]; then
    echo ""
    echo "--- Role Groups ---"
    for ROLE in "plms-admins" "plms-organizations" "plms-mentors" "plms-students" "plms-faculty"; do
        check "Role group $ROLE exists" \
            "api_get \"/groups/$GROUP_ID/subgroups\" | jq -e \".[] | select(.full_path | endswith(\\\"/$ROLE\\\"))\"" \
            "exists"
    done
fi

# 7. Service account exists
echo ""
echo "--- Service Account ---"
check "Service account 'plms-svc' exists" \
    "api_get \"/users?username=plms-svc\" | jq -e '.[0].id'" \
    "exists"

# 8. Break-glass admin login works
echo ""
echo "--- Break-glass Admin ---"
check "Break-glass login URL accessible" \
    "curl -sf \"$GITLAB_URL/users/sign_in?auto_sign_in=false\" | grep -q \"Username\"" \
    "shows login form"

# Summary
echo ""
echo "=== Verification Summary ==="
if [[ $FAILED -eq 0 ]]; then
    echo "✓ All checks passed!"
    exit 0
else
    echo "✗ Some checks failed. Review output above."
    exit 1
fi