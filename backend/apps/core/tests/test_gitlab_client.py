from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase, override_settings

from apps.core.gitlab_client import GitLabClient


def _resp(status=200, data=None):
    r = MagicMock(status_code=status, text="")
    r.json.return_value = data if data is not None else {}
    return r


USER = {"id": 7, "username": "ram", "email": "ram@kings.edu.np", "name": "Ram", "state": "active", "web_url": "u"}


@override_settings(GITLAB_URL="http://gitlab", GITLAB_SYNC_TOKEN="t", GITLAB_GROUP_ID="3")
class GitLabClientTest(SimpleTestCase):
    def test_create_user_sends_sso_identity(self):
        with patch("requests.Session.request", return_value=_resp(201, USER)) as req:
            GitLabClient().create_user("ram@kings.edu.np", "ram", "Ram", provider="openid_connect", extern_uid="abc")
        body = req.call_args.kwargs["json"]
        self.assertEqual(body["provider"], "openid_connect")
        self.assertEqual(body["extern_uid"], "abc")
        self.assertTrue(body["skip_confirmation"])
        self.assertEqual(body["projects_limit"], 0)
        self.assertNotIn("password", body)

    def test_find_user_by_extern_uid(self):
        with patch("requests.Session.request", return_value=_resp(200, [USER])) as req:
            user = GitLabClient().find_user_by_extern_uid("openid_connect", "abc")
        self.assertEqual(user.id, 7)
        self.assertEqual(req.call_args.kwargs["params"], {"provider": "openid_connect", "extern_uid": "abc"})

    def test_get_group_404_is_none(self):
        with patch("requests.Session.request", return_value=_resp(404)):
            self.assertIsNone(GitLabClient().get_group("plms/kings"))

    def test_get_group_encodes_path(self):
        with patch("requests.Session.request", return_value=_resp(200, {"id": 9, "full_path": "plms/kings"})) as req:
            GitLabClient().get_group("plms/kings")
        self.assertTrue(req.call_args.args[1].endswith("/api/v4/groups/plms%2Fkings"))

    def test_list_members_maps_levels(self):
        data = [{"id": 1, "access_level": 50}, {"id": 7, "access_level": 30}]
        with patch("requests.Session.request", return_value=_resp(200, data)):
            self.assertEqual(GitLabClient().list_members(5), {1: 50, 7: 30})

    def test_create_repo_uses_given_namespace(self):
        repo = {"id": 5, "web_url": "w", "ssh_url_to_repo": "s", "http_url_to_repo": "h",
                "path": "p", "path_with_namespace": "plms/k/c/p"}
        with patch("requests.Session.request", return_value=_resp(201, repo)) as req:
            GitLabClient().create_repo("P", "p", namespace_id=42)
        self.assertEqual(req.call_args.kwargs["json"]["namespace_id"], 42)

    def test_get_project_encodes_path_and_404_is_none(self):
        repo = {"id": 5, "web_url": "w", "ssh_url_to_repo": "s", "http_url_to_repo": "h",
                "path": "p", "path_with_namespace": "plms/k/c/p"}
        with patch("requests.Session.request", return_value=_resp(200, repo)) as req:
            self.assertEqual(GitLabClient().get_project("plms/k/c/p").id, 5)
        self.assertTrue(req.call_args.args[1].endswith("/api/v4/projects/plms%2Fk%2Fc%2Fp"))
        with patch("requests.Session.request", return_value=_resp(404)):
            self.assertIsNone(GitLabClient().get_project("plms/k/c/p"))

    def test_user_carries_admin_bot_and_identities(self):
        data = dict(USER, is_admin=True, bot=True,
                    identities=[{"provider": "openid_connect", "extern_uid": "abc", "saml_provider_id": None}])
        with patch("requests.Session.request", return_value=_resp(200, data)):
            user = GitLabClient().find_user_by_id(7)
        self.assertTrue(user.is_admin)
        self.assertTrue(user.bot)
        self.assertEqual(user.identities, [{"provider": "openid_connect", "extern_uid": "abc"}])

    def test_current_user_id_is_cached_per_token(self):
        from apps.core import gitlab_client
        gitlab_client._current_user_ids.clear()
        with patch("requests.Session.request", return_value=_resp(200, dict(USER, id=2))) as req:
            self.assertEqual(GitLabClient().current_user_id(), 2)
            self.assertEqual(GitLabClient().current_user_id(), 2)
        self.assertEqual(req.call_count, 1)
        self.assertTrue(req.call_args.args[1].endswith("/api/v4/user"))
