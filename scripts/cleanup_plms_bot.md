# PLMS Bot Account Cleanup Commands

These commands retire the old `plms-bot` service account and its `:sudo` personal access token.
Run these in the GitLab Rails console (`gitlab-rails console`) after verifying all migrations are complete.

## GitLab 17.4 Documentation References

- [GitLab Rails Console](https://docs.gitlab.com/ee/administration/rails_console.html)
- [User Management](https://docs.gitlab.com/ee/api/users.html)
- [Personal Access Tokens](https://docs.gitlab.com/ee/user/profile/personal_access_tokens.html)
- [Group Members](https://docs.gitlab.com/ee/api/members.html)

---

## 1. Find the plms-bot User

```ruby
# Find the plms-bot user
bot = User.find_by(username: 'plms-bot')
puts "Found bot: #{bot&.id} - #{bot&.username} - #{bot&.email}"
```

## 2. List and Revoke All Personal Access Tokens for plms-bot

```ruby
# List all PATs for plms-bot
bot = User.find_by(username: 'plms-bot')
if bot
  bot.personal_access_tokens.each do |pat|
    puts "Token: #{pat.name} (id: #{pat.id}) - scopes: #{pat.scopes} - expires: #{pat.expires_at} - revoked: #{pat.revoked?}"
  end
else
  puts "plms-bot user not found"
end

# Revoke all PATs
bot.personal_access_tokens.update_all(revoked: true, revoked_at: Time.current)
puts "All PATs revoked for plms-bot"
```

## 3. Remove plms-bot from All Groups/Projects

```ruby
# Remove from all groups
bot = User.find_by(username: 'plms-bot')
GroupMember.where(user_id: bot.id).destroy_all
puts "Removed from all groups"

# Remove from all projects
ProjectMember.where(user_id: bot.id).destroy_all
puts "Removed from all projects"
```

## 4. Block the plms-bot User

```ruby
# Block the user (prevents login, keeps data for audit)
bot = User.find_by(username: 'plms-bot')
bot.update!(state: 'blocked')
puts "plms-bot blocked"
```

## 5. Optional: Delete the User (Irreversible!)

```ruby
# WARNING: This is permanent and cannot be undone!
# Only run after verifying no dependencies remain
bot = User.find_by(username: 'plms-bot')
bot.destroy!
puts "plms-bot permanently deleted"
```

## 6. Verify Cleanup

```ruby
# Verify no PATs remain
bot = User.find_by(username: 'plms-bot')
puts "Remaining PATs: #{bot.personal_access_tokens.where(revoked: false).count}"

# Verify no group/project memberships
puts "Group memberships: #{GroupMember.where(user_id: bot.id).count}"
puts "Project memberships: #{ProjectMember.where(user_id: bot.id).count}"

# Verify user is blocked
puts "User state: #{bot.state}"
```

---

## Automation Script (Run as Single Command)

```bash
# Save this as cleanup_plms_bot.rb and run: gitlab-rails runner cleanup_plms_bot.rb

bot = User.find_by(username: 'plms-bot')
unless bot
  puts "plms-bot user not found, nothing to clean up"
  exit 0
end

puts "=== Cleaning up plms-bot (ID: #{bot.id}) ==="

# 1. Revoke all PATs
pat_count = bot.personal_access_tokens.where(revoked: false).update_all(revoked: true, revoked_at: Time.current)
puts "Revoked #{pat_count} active PAT(s)"

# 2. Remove group memberships
group_count = GroupMember.where(user_id: bot.id).destroy_all.count
puts "Removed from #{group_count} group(s)"

# 3. Remove project memberships
project_count = ProjectMember.where(user_id: bot.id).destroy_all.count
puts "Removed from #{project_count} project(s)"

# 4. Block the user
bot.update!(state: 'blocked')
puts "User blocked (state: #{bot.state})"

# 5. Verify
remaining_pats = bot.personal_access_tokens.where(revoked: false).count
group_memberships = GroupMember.where(user_id: bot.id).count
project_memberships = ProjectMember.where(user_id: bot.id).count

puts "\n=== Verification ==="
puts "Remaining active PATs: #{remaining_pats}"
puts "Group memberships: #{group_memberships}"
puts "Project memberships: #{project_memberships}"
puts "User state: #{bot.state}"

if remaining_pats == 0 && group_memberships == 0 && project_memberships == 0 && bot.state == 'blocked'
  puts "\n✅ Cleanup successful!"
else
  puts "\n⚠️ Cleanup incomplete - manual review required"
end
```

---

## Recovery / Break-Glass Procedure

If something goes wrong and you need to restore access:

```ruby
# Unblock the user (if blocked)
bot = User.find_by(username: 'plms-bot')
bot.update!(state: 'active')

# Create a new PAT with :sudo scope (admin only)
new_pat = bot.personal_access_tokens.create!(
  name: 'break-glass-recovery',
  scopes: [:api, :read_api, :read_user, :sudo],
  expires_at: 1.day.from_now
)
puts "New PAT: #{new_pat.token}"
```

---

## Verification Checklist

- [ ] All PATs for plms-bot are revoked
- [ ] plms-bot removed from all groups
- [ ] plms-bot removed from all projects
- [ ] plms-bot user is blocked
- [ ] No active PATs remain
- [ ] No group memberships remain
- [ ] No project memberships remain
- [ ] User state is 'blocked'
- [ ] Audit log entry created for the cleanup