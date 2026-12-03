/**
 * Public GitLab address (git.kingscollege.edu.np in production).
 * Empty when GitLab is not deployed, so GitLab links can be hidden.
 * Local dev falls back to the docker-compose GitLab on port 8929.
 */
const configured = (import.meta.env.VITE_GITLAB_PUBLIC_URL || '').replace(/\/+$/, '');

export const gitlabPublicUrl: string =
  configured || (import.meta.env.DEV ? 'http://localhost:8929' : '');
