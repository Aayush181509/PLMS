-- ============================================================================
-- PLMS Seed Data
-- Default role permissions for the application
-- ============================================================================

-- Admin — full access
INSERT INTO role_permissions (role, permissions, updated_by)
VALUES (
    'admin',
    '["users:read", "users:write", "users:delete", "roles:read", "roles:write", "orgs:read", "orgs:write", "settings:read", "settings:write"]',
    'system'
) ON CONFLICT (role) DO NOTHING;

-- Organization — can view users, mentors, students, orgs
INSERT INTO role_permissions (role, permissions, updated_by)
VALUES (
    'organization',
    '["users:read", "mentors:read", "students:read", "orgs:read"]',
    'system'
) ON CONFLICT (role) DO NOTHING;

-- Mentor — can view students and manage projects
INSERT INTO role_permissions (role, permissions, updated_by)
VALUES (
    'mentor',
    '["students:read", "projects:read", "projects:write"]',
    'system'
) ON CONFLICT (role) DO NOTHING;

-- Faculty — can view students, projects, and reports
INSERT INTO role_permissions (role, permissions, updated_by)
VALUES (
    'faculty',
    '["students:read", "projects:read", "reports:read"]',
    'system'
) ON CONFLICT (role) DO NOTHING;

-- Student — can view projects and manage own profile
INSERT INTO role_permissions (role, permissions, updated_by)
VALUES (
    'student',
    '["projects:read", "profile:read", "profile:write"]',
    'system'
) ON CONFLICT (role) DO NOTHING;
