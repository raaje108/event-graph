import io
import json
import unittest
from unittest.mock import patch

import requests
import web_app as app
from research_agents.public_http import PublicSession, public_address


class SecurityTests(unittest.TestCase):
    def setUp(self):
        app.JOBS.clear()
        app.STARTS.clear()

    def test_invalid_input(self):
        for data in [None, [], {"topic": []}, {"topic": "  "}, {"topic": "x", "limit": True},
                     {"topic": "x", "limit": 21}, {"topic": "x", "start": 42},
                     {"topic": "x", "start": "2020-05-10", "end": "2010-10-10"}]:
            body = json.dumps(data).encode()
            env = {"CONTENT_TYPE": "application/json", "CONTENT_LENGTH": str(len(body)),
                   "wsgi.input": io.BytesIO(body)}
            self.assertEqual(app.api(env, "/api/research", "POST")[0], 400)

    @patch.object(app.WORKERS, "submit")
    def test_no_unbounded_queue(self, submit):
        for _ in range(app.MAX_ACTIVE):
            self.assertEqual(app.submit({"topic": "history"})[0], 202)
        self.assertEqual(app.submit({"topic": "history"})[0], 429)
        self.assertEqual(submit.call_count, app.MAX_ACTIVE)

    @patch.object(app.WORKERS, "submit")
    def test_expiry_and_rate(self, submit):
        for _ in range(6):
            code, data = app.submit({"topic": "history"})
            self.assertEqual(code, 202)
            app.JOBS[data["job_id"]]["expires"] = 0
        self.assertEqual(app.submit({"topic": "history"})[0], 429)
        self.assertFalse(app.JOBS)

    def test_public_only(self):
        for addr in ["127.0.0.1", "10.1.2.3", "169.254.169.254", "::1", "::ffff:127.0.0.1", "ff02::1"]:
            with self.assertRaises(requests.RequestException):
                public_address(addr)
        for url in ["http://example.com", "https://a:b@example.com", "https://example.com:8080"]:
            with self.assertRaises(requests.RequestException):
                PublicSession().get(url, timeout=1)

    @patch("research_agents.public_http.urllib3.HTTPSConnectionPool")
    def test_redirect_destination_rechecked(self, pool):
        response = pool.return_value.__enter__.return_value.urlopen.return_value.__enter__.return_value
        response.get_redirect_location.return_value = "https://127.0.0.1/private"
        with self.assertRaises(requests.RequestException):
            PublicSession().get("https://1.1.1.1/", timeout=2)
        self.assertEqual(pool.call_count, 1)

    @patch("research_agents.public_http.urllib3.HTTPSConnectionPool")
    @patch("research_agents.public_http.socket.getaddrinfo")
    def test_numeric_connection_and_response_limit(self, dns, pool):
        dns.return_value = [(None, None, None, None, ("1.1.1.1", 443))]
        response = pool.return_value.__enter__.return_value.urlopen.return_value.__enter__.return_value
        response.get_redirect_location.return_value = False
        response.headers = {}
        response.stream.return_value = [b"x" * 1025]
        with patch("research_agents.public_http.MAX_BYTES", 1024), self.assertRaises(requests.RequestException):
            PublicSession().get("https://example.com", timeout=5)
        self.assertEqual(dns.call_count, 1)
        self.assertEqual(pool.call_args.args[0], "1.1.1.1")
        self.assertEqual(pool.call_args.kwargs["assert_hostname"], "example.com")
