# PLMS <-> GitLab bootstrap. Run inside the GitLab container:
#   docker compose cp deploy/gitlab-bootstrap.rb gitlab:/tmp/plms-bootstrap.rb
#   docker compose exec gitlab gitlab-rails runner /tmp/plms-bootstrap.rb
# Idempotent. Each run revokes the previous "plms-sync" token and prints a new one.
# Copy the two printed lines into .env, then: docker compose up -d backend (or backend-dev)

BOT_USERNAME = 'plms-bot'
GROUP_PATH   = 'plms'

def unwrap(result, key)
  result.respond_to?(:payload) ? result.payload[key] : result
end

# Creating an admin user requires an existing admin as the acting user.
root = User.admins.order(:id).first or raise 'no admin user found'

org = defined?(Organizations::Organization) ? Organizations::Organization.default_organization : nil

bot = User.find_by_username(BOT_USERNAME)
unless bot
  password = SecureRandom.base64(48)
  params = {
    username: BOT_USERNAME, name: 'PLMS Sync', email: 'plms-bot@plms.invalid',
    password: password, password_confirmation: password,
    admin: true, skip_confirmation: true, can_create_group: true, projects_limit: 100_000
  }
  params[:organization_id] = org.id if org
  bot = unwrap(Users::CreateService.new(root, params).execute, :user)
  raise "could not create #{BOT_USERNAME}: #{bot.errors.full_messages.join(', ')}" unless bot&.persisted?
end
bot.update!(admin: true) unless bot.admin?
bot.activate if bot.blocked?

# Accounts come only from PLMS: no public sign-up.
Gitlab::CurrentSettings.update!(signup_enabled: false) if Gitlab::CurrentSettings.signup_enabled?

group = Group.find_by_full_path(GROUP_PATH)
unless group
  params = { name: 'PLMS', path: GROUP_PATH, visibility_level: Gitlab::VisibilityLevel::PRIVATE }
  params[:organization_id] = org.id if org
  group = unwrap(Groups::CreateService.new(bot, params).execute, :group)
  raise "could not create group #{GROUP_PATH}: #{group.errors.full_messages.join(', ')}" unless group&.persisted?
end
group.add_owner(bot) unless group.owners.include?(bot)

bot.personal_access_tokens.active.where(name: 'plms-sync').each(&:revoke!)
token = bot.personal_access_tokens.create!(
  name: 'plms-sync', scopes: ['api'], expires_at: 364.days.from_now.to_date,
  **(org && PersonalAccessToken.column_names.include?('organization_id') ? { organization_id: org.id } : {})
)

puts "GITLAB_SYNC_TOKEN=#{token.token}"
puts "GITLAB_GROUP_ID=#{group.id}"
puts "# token expires #{token.expires_at} - rerun this script before then"
