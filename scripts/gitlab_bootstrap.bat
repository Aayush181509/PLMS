@echo off
REM GitLab Bootstrap Script for PLMS (Windows)
REM This script sets up the initial GitLab configuration for PLMS.
REM Run after starting GitLab container: docker compose -f docker-compose.yml -f database/docker-compose.gitlab.yml up -d gitlab
REM Wait for healthcheck to pass (3-5 minutes on first boot), then run this script.
REM Idempotent: safe to re-run.

setlocal enabledelayedexpansion

REM Colors for output (using ANSI codes if supported)
for /f %%a in ('echo prompt $E ^| cmd') do set "ESC=%%a"
set "GREEN=%ESC%[0;32m"
set "YELLOW=%ESC%[1;33m"
set "RED=%ESC%[0;31m"
set "NC=%ESC%[0m"

REM Check if GITLAB_ROOT_PASSWORD is set
if "%GITLAB_ROOT_PASSWORD%"=="" (
    echo %RED%[ERROR]%NC% GITLAB_ROOT_PASSWORD environment variable is not set.
    echo %RED%[ERROR]%NC% Set it before running: set GITLAB_ROOT_PASSWORD=your-secure-password
    exit /b 1
)

echo %GREEN%[INFO]%NC% Waiting for GitLab to be ready...

REM Wait for GitLab to be ready (up to 5 minutes)
set "READY=0"
for /l %%i in (1,1,60) do (
    docker compose -f docker-compose.yml -f database/docker-compose.gitlab.yml exec -T gitlab curl -sf http://localhost:8929/-/health >nul 2>&1
    if !errorlevel! equ 0 (
        set "READY=1"
        echo %GREEN%[INFO]%NC% GitLab is ready!
        goto :bootstrap
    )
    timeout /t 5 /nobreak >nul
)

if %READY% equ 0 (
    echo %RED%[ERROR]%NC% GitLab did not become ready in time.
    exit /b 1
)

:bootstrap
echo %GREEN%[INFO]%NC% Running GitLab bootstrap...

REM Run the bootstrap via gitlab-rails runner
docker compose -f docker-compose.yml -f database/docker-compose.gitlab.yml exec -T gitlab gitlab-rails runner ^
"require 'securerandom'; ^
svc = User.find_by(username: 'plms-service'); ^
if svc.nil?; ^
  svc = User.new(username: 'plms-service', email: 'plms-service@plms.local', name: 'PLMS Service Account', admin: true, skip_confirmation: true, password: SecureRandom.hex(32), password_confirmation: SecureRandom.hex(32)); ^
  svc.save!; ^
  puts 'Created plms-service admin user (id: ' + svc.id.to_s + ')'; ^
else; ^
  svc.update!(admin: true) unless svc.admin?; ^
  puts 'plms-service admin user already exists (id: ' + svc.id.to_s + ')'; ^
end; ^
token_name = 'plms-service-token'; ^
existing_token = svc.personal_access_tokens.find_by(name: token_name); ^
if existing_token; ^
  if existing_token.expires_at && existing_token.expires_at < 30.days.from_now; ^
    existing_token.revoke!; ^
    existing_token = nil; ^
    puts 'Revoked expired plms-service token'; ^
  else; ^
    puts 'plms-service token already exists and is valid'; ^
  end; ^
end; ^
if existing_token.nil?; ^
  expires_at = 90.days.from_now.to_date; ^
  new_token = svc.personal_access_tokens.create!(name: token_name, scopes: [:api], expires_at: expires_at, impersonation: false); ^
  token_value = new_token.token; ^
  puts '=== BOOTSTRAP OUTPUT ==='; ^
  puts 'GITLAB_SYNC_TOKEN=' + token_value; ^
  puts '========================'; ^
  puts 'Created new plms-service personal access token (expires: ' + expires_at.to_s + ')'; ^
else; ^
  puts 'Using existing plms-service token'; ^
end; ^
group = Group.find_by_full_path('plms'); ^
if group.nil?; ^
  group = Groups::CreateService.new(svc, { name: 'PLMS', path: 'plms', visibility_level: Gitlab::VisibilityLevel::PRIVATE, parent_id: nil }).execute; ^
  if group.persisted?; ^
    puts 'Created plms group (id: ' + group.id.to_s + ')'; ^
    puts '=== BOOTSTRAP OUTPUT ==='; ^
    puts 'GITLAB_GROUP_ID=' + group.id.to_s; ^
    puts '========================'; ^
  else; ^
    raise 'Failed to create group: ' + group.errors.full_messages.join(', '); ^
  end; ^
else; ^
  group.update!(visibility_level: Gitlab::VisibilityLevel::PRIVATE) unless group.private?; ^
  puts 'plms group already exists (id: ' + group.id.to_s + ')'; ^
  puts '=== BOOTSTRAP OUTPUT ==='; ^
  puts 'GITLAB_GROUP_ID=' + group.id.to_s; ^
  puts '========================'; ^
end; ^
ApplicationSetting.current.update!(signup_enabled: false); ^
puts 'Disabled public sign-up'; ^
ApplicationSetting.current.update!(require_admin_approval_after_user_signup: true); ^
puts 'Enabled admin approval for sign-up'; ^
puts 'GitLab bootstrap completed successfully!'"

echo %GREEN%[INFO]%NC% Bootstrap completed. Copy the GITLAB_SYNC_TOKEN and GITLAB_GROUP_ID values above into your backend/.env file.