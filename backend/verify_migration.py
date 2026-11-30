import os
os.chdir('C:/Users/Dell/bidding/plms/plms-app/backend')
os.environ['DB_HOST'] = 'localhost'
os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings'
import django; django.setup()
from django.db import connection

def q(sql):
    cursor = connection.cursor()
    cursor.execute(sql)
    return cursor.fetchall()

print('=== POST-MIGRATION TABLE COUNTS ===')
tables = [
    ('identities', 'identities'), ('organizations', 'organizations'),
    ('classrooms', 'classrooms'), ('classroom_students', 'classroom_students'),
    ('projects', 'projects'), ('project_members', 'project_members'),
    ('project_mentors', 'project_mentors'), ('milestones', 'milestones'),
    ('tasks', 'tasks'), ('task_dependencies', 'task_dependencies'),
    ('comments', 'comments'), ('mentor_feedback', 'mentor_feedback'),
    ('weekly_logs', 'weekly_logs'), ('meetings', 'meetings'),
    ('meeting_attendees', 'meeting_attendees'), ('templates', 'templates'),
]
for label, tbl in tables:
    rows = q(f'SELECT count(*) FROM {tbl}')
    print(f'  {label:<25} {rows[0][0]}')

print('\n=== ALL PROJECTS ===')
for r in q('''SELECT p.title, o.slug, i.email, c.name, p.status, p.firestore_id
    FROM projects p JOIN organizations o ON p.org_id = o.id
    LEFT JOIN identities i ON p.owner_id = i.id
    LEFT JOIN classrooms c ON p.classroom_id = c.id'''):
    print(f'  {r[0]:<40} org={r[1]:<12} owner={r[2]:<30} classroom={r[3]}')

print('\n=== MILESTONES (Drone Nav) ===')
for r in q('''SELECT m.title, m.status, m.completion_percentage, m.deadline
    FROM milestones m JOIN projects p ON m.project_id = p.id WHERE p.firestore_id='proj_drone_nav' '''):
    print(f'  {r[0]:<50} status={r[1]:<12} pct={r[2]}%  deadline={r[3]}')

print('\n=== TASKS (Drone Nav) ===')
for r in q('''SELECT t.title, t.status, t.priority, i.email
    FROM tasks t JOIN projects p ON t.project_id = p.id
    LEFT JOIN identities i ON t.assignee_id = i.id WHERE p.firestore_id='proj_drone_nav' '''):
    print(f'  {r[0]:<45} status={r[1]:<12} priority={r[2]:<8} assignee={r[3]}')

print('\n=== TASK DEPENDENCIES ===')
for r in q('''SELECT t1.title, t2.title FROM task_dependencies td
    JOIN tasks t1 ON td.from_task_id = t1.id JOIN tasks t2 ON td.to_task_id = t2.id'''):
    print(f'  {r[0]} -> {r[1]}')

print('\n=== AUTO-CREATED IDENTITIES ===')
for r in q("SELECT email, name, role, email_verified FROM identities WHERE email_verified = false"):
    print(f'  {r[0]:<40} name={r[1]:<25} role={r[2]}')

print('\n=== COMMENTS ===')
for r in q('''SELECT c.message, i.name, p.title FROM comments c
    JOIN identities i ON c.author_id = i.id JOIN projects p ON c.project_id = p.id'''):
    print(f'  "{r[0][:60]}" by {r[1]} on {r[2]}')

print('\n=== FEEDBACK ===')
for r in q('''SELECT mf.feedback_text, i.name, p.title, mf.rating
    FROM mentor_feedback mf JOIN identities i ON mf.mentor_id = i.id
    JOIN projects p ON mf.project_id = p.id'''):
    print(f'  "{r[0][:60]}" by {r[1]} on {r[2]} rating={r[3]}')

print('\n=== CLASSROOM STUDENTS ===')
for r in q('''SELECT c.name, i.name, i.email FROM classroom_students cs
    JOIN classrooms c ON cs.classroom_id = c.id JOIN identities i ON cs.student_id = i.id'''):
    print(f'  {r[0]}: {r[1]} ({r[2]})')

print('\n=== MEETING ===')
for r in q('''SELECT m.title, m.date, m.status, p.title FROM meetings m
    JOIN projects p ON m.project_id = p.id'''):
    print(f'  {r[0]} | {r[1]} | {r[2]} | {r[3]}')
