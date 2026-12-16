import unittest
import os
import sys
import json
from unittest.mock import patch, MagicMock
import requests
from flask import Flask
from utk_curio.backend.app.api.routes import bp

# Initialize the Flask app for testing
app = Flask(__name__)
app.register_blueprint(bp)

# Modify sys.path to include the backend folder
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'backend')))

test_data = {
    "workflow": "test_workflow",
    "data": {
        "workflow_name": "test_workflow",
        "activity_name": "PYTHON_COMPUTATION",
        "activityexec_start_time": "2025-05-09T02:00:00",
        "activityexec_end_time": "2025-05-09T03:00:00",
        "types_input": {"input_relation_1": 1},
        "types_output": {"output_relation_1": 1},
        "activity_source_code": "return sum(args[0]) / len(args[0])",
        "input": {
            "dataType": "dataframe",
            "path": "./examples/data/test.data"
        }
    }
}

class TestRoutes(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.client = app.test_client()

    def test_live(self):
        response = self.client.get('/live')
        self.assertEqual(response.data.decode('utf-8'), 'Backend is live.')
        self.assertEqual(response.status_code, 200)


class TestExecutionRelaysTheSandboxReply(unittest.TestCase):
    """A run's reply from the sandbox reaches the browser unchanged.

    The bare app has no user database, so the signed-in user is patched, and
    the sandbox answers with a fixed reply. The sandbox's own tests run the
    code for real (``sandbox/tests/test_sandbox.py``).
    """

    @classmethod
    def setUpClass(cls):
        cls.client = app.test_client()
        cls._user_patch = patch(
            "utk_curio.backend.app.users.dependencies.get_current_user",
            return_value=MagicMock(is_guest=False),
        )
        cls._user_patch.start()

    @classmethod
    def tearDownClass(cls):
        cls._user_patch.stop()

    def _sandbox_replies(self, mock_session, reply):
        response = MagicMock(status_code=200)
        response.json.return_value = reply
        mock_session.post.return_value = response

    @patch("utk_curio.backend.app.execution.sandbox_client._sandbox_session")
    def test_process_python_code(self, mock_session):
        reply = {
            "stdout": "computed\n", "stderr": "",
            "output": {"path": "artifact-1", "dataType": "float"},
        }
        self._sandbox_replies(mock_session, reply)
        code = test_data["data"]["activity_source_code"]
        response = self.client.post('/processPythonCode', json={
            "code": code,
            "nodeType": test_data["data"]["activity_name"],
            "input": {
                "dataType": test_data["data"]["input"]["dataType"],
                "path": test_data["data"]["input"]["path"],
            },
        }, headers={"Authorization": "Bearer test-token"})
        self.assertEqual(response.status_code, 200, response.data)
        data = response.get_json()
        self.assertEqual(data['stdout'], reply['stdout'])
        self.assertEqual(data['stderr'], reply['stderr'])
        self.assertEqual(data['output'], reply['output'])
        self.assertIsNone(data['missingModule'])
        url = mock_session.post.call_args.args[0]
        self.assertTrue(url.endswith('/exec'), url)
        sent = json.loads(mock_session.post.call_args.kwargs['data'])
        self.assertEqual(sent['code'], code)
        self.assertEqual(sent['file_path'], test_data["data"]["input"]["path"])

    @patch("utk_curio.backend.app.execution.sandbox_client._sandbox_session")
    def test_process_javascript_code_no_input(self, mock_session):
        """JS execution with no upstream input via /processJavaScriptCode."""
        reply = {"stdout": "", "stderr": "", "output": {"path": "artifact-2", "dataType": "int"}}
        self._sandbox_replies(mock_session, reply)
        response = self.client.post('/processJavaScriptCode', json={
            "code": "return 42;",
            "nodeType": "JS_COMPUTATION",
            "input": {},
        }, headers={"Authorization": "Bearer test-token"})
        self.assertEqual(response.status_code, 200, response.data)
        data = response.get_json()
        self.assertEqual(data['output'], reply['output'])
        self.assertEqual(data['stdout'], reply['stdout'])
        self.assertEqual(data['stderr'], reply['stderr'])
        url = mock_session.post.call_args.args[0]
        self.assertTrue(url.endswith('/execJs'), url)
        self.assertEqual(json.loads(mock_session.post.call_args.kwargs['data'])['code'], "return 42;")


class TestSandboxTransportErrors(unittest.TestCase):
    """Verify the sandbox client's requests.Timeout / ConnectionError become
    structured JSON error responses (504 / 502) instead of letting them
    propagate as unhandled exceptions that surface to the browser as opaque
    'NetworkError when attempting to fetch resource'.

    The previous behaviour: an unhandled `requests.Timeout` from the bridge
    call would crash the request thread, Werkzeug would close the connection
    mid-flight, and the browser's `fetch` would reject with no useful info.

    These tests mock out (a) the auth dependency and (b) the sandbox HTTP
    session, so they run without a live sandbox or user database.
    """

    @classmethod
    def setUpClass(cls):
        cls.client = app.test_client()
        # `require_auth` inside routes.py imports `get_current_user` from
        # `utk_curio.backend.app.users.dependencies`. Patching that name so
        # the auth check passes without touching SQLAlchemy.
        cls._user_patch = patch(
            "utk_curio.backend.app.users.dependencies.get_current_user",
            return_value=MagicMock(is_guest=False),
        )
        cls._user_patch.start()

    @classmethod
    def tearDownClass(cls):
        cls._user_patch.stop()

    def _auth_headers(self):
        return {"Authorization": "Bearer test-token"}

    # ---- /processPythonCode -------------------------------------------------

    @patch("utk_curio.backend.app.execution.sandbox_client._sandbox_session")
    def test_processPythonCode_504_on_sandbox_timeout(self, mock_session):
        mock_session.post.side_effect = requests.Timeout("simulated read timeout")
        resp = self.client.post(
            '/processPythonCode',
            json={"code": "    return 1", "nodeType": "DATA_LOADING", "input": {}},
            headers=self._auth_headers(),
        )
        self.assertEqual(resp.status_code, 504, resp.data)
        body = resp.get_json()
        self.assertEqual(body['error'], 'sandbox_timeout')
        self.assertEqual(body['path'], '/exec')
        self.assertEqual(body['timeout_seconds'], 600)
        self.assertIn('did not respond', body['message'])
        # The response is structured JSON, not a raw exception string —
        # this is what fixes the "NetworkError when attempting to fetch
        # resource" the browser used to see.
        self.assertIsInstance(body['message'], str)

    @patch("utk_curio.backend.app.execution.sandbox_client._sandbox_session")
    def test_processPythonCode_502_on_sandbox_unreachable(self, mock_session):
        mock_session.post.side_effect = requests.ConnectionError("connection refused")
        resp = self.client.post(
            '/processPythonCode',
            json={"code": "    return 1", "nodeType": "DATA_LOADING", "input": {}},
            headers=self._auth_headers(),
        )
        self.assertEqual(resp.status_code, 502, resp.data)
        body = resp.get_json()
        self.assertEqual(body['error'], 'sandbox_unreachable')
        self.assertIn('Could not reach the sandbox', body['message'])
        self.assertIn('/exec', body['message'])

    # ---- /processJavaScriptCode --------------------------------------------

    @patch("utk_curio.backend.app.execution.sandbox_client._sandbox_session")
    def test_processJavaScriptCode_504_on_sandbox_timeout(self, mock_session):
        mock_session.post.side_effect = requests.Timeout("simulated")
        resp = self.client.post(
            '/processJavaScriptCode',
            json={"code": "return 42;", "nodeType": "JS_COMPUTATION", "input": {}},
            headers=self._auth_headers(),
        )
        self.assertEqual(resp.status_code, 504, resp.data)
        body = resp.get_json()
        self.assertEqual(body['error'], 'sandbox_timeout')
        self.assertEqual(body['path'], '/execJs')
        self.assertEqual(body['timeout_seconds'], 600)

    # ---- /get --------------------------------------------------------------

    @patch("utk_curio.backend.app.execution.sandbox_client._sandbox_session")
    def test_get_504_on_sandbox_timeout(self, mock_session):
        mock_session.get.side_effect = requests.Timeout("simulated")
        resp = self.client.get(
            '/get?fileName=art_test_id',
            headers=self._auth_headers(),
        )
        self.assertEqual(resp.status_code, 504, resp.data)
        body = resp.get_json()
        self.assertEqual(body['error'], 'sandbox_timeout')
        self.assertEqual(body['path'], '/get')
        self.assertEqual(body['timeout_seconds'], 300)

    @patch("utk_curio.backend.app.execution.sandbox_client._sandbox_session")
    def test_get_preview_504_on_sandbox_timeout(self, mock_session):
        mock_session.get.side_effect = requests.Timeout("simulated")
        resp = self.client.get(
            '/get-preview?fileName=art_test_id',
            headers=self._auth_headers(),
        )
        self.assertEqual(resp.status_code, 504, resp.data)
        body = resp.get_json()
        self.assertEqual(body['error'], 'sandbox_timeout')
        self.assertEqual(body['path'], '/get')
        # /get-preview keeps a tighter limit because the response is bounded
        # to maxRows by design.
        self.assertEqual(body['timeout_seconds'], 60)

    # ---- The words of a timeout ----------------------------------------------

    @patch("utk_curio.backend.app.execution.sandbox_client._sandbox_session")
    def test_a_timeout_of_a_call_that_runs_no_node_names_the_call_and_no_node(self, mock_session):
        """A call of the sandbox that runs no node and gets nothing back in
        its time says which call did not answer and after how long, and
        nothing of a node (``sandbox_client.timeout_words``): ``/get`` through
        its route, whose answer sends no headers, and a store of rows asked
        directly, whose answer stops on its way."""
        from urllib3.exceptions import ReadTimeoutError

        from utk_curio.backend.app.execution import sandbox_client

        mock_session.get.side_effect = requests.Timeout("simulated")
        resp = self.client.get('/get?fileName=art_test_id', headers=self._auth_headers())
        self.assertEqual(resp.status_code, 504, resp.data)
        self.assertEqual(resp.get_json()['message'], 'The sandbox did not respond within 300s on /get.')

        stopped = ReadTimeoutError(None, '/artifacts/store', 'Read timed out.')
        mock_session.post.side_effect = requests.ConnectionError(stopped)
        with self.assertRaises(sandbox_client.SandboxTransportError) as raised:
            sandbox_client.sandbox_request('post', '/artifacts/store', label='store', timeout=7)
        self.assertEqual(raised.exception.status, 504)
        self.assertEqual(raised.exception.payload, {
            'error': 'sandbox_timeout',
            'message': 'The sandbox did not respond within 7s on /artifacts/store.',
            'path': '/artifacts/store',
            'timeout_seconds': 7,
        })

    @patch("utk_curio.backend.app.execution.sandbox_client._sandbox_session")
    def test_a_node_runs_timeout_says_the_node_is_likely_still_running(self, mock_session):
        """A node's run, Python's ``/exec`` or JavaScript's ``/execJs``, that
        gets nothing back in its time says which call did not answer and
        after how long, that the node is likely still running, and how to
        trim a large load."""
        mock_session.post.side_effect = requests.Timeout("simulated")
        runs = (
            ('/processPythonCode', {"code": "    return 1", "nodeType": "DATA_LOADING", "input": {}}, '/exec'),
            ('/processJavaScriptCode', {"code": "return 42;", "nodeType": "JS_COMPUTATION", "input": {}}, '/execJs'),
        )
        for route, body, path in runs:
            resp = self.client.post(route, json=body, headers=self._auth_headers())
            self.assertEqual(resp.status_code, 504, resp.data)
            self.assertEqual(resp.get_json()['message'], (
                f'The sandbox did not respond within 600s on {path}. '
                'The node is likely still running - check the sandbox log. '
                'For large data loads, consider trimming columns or rows before returning from the node.'
            ), path)

    # ---- Smoke test: timeout knobs are wired through to requests.post -----

    @patch("utk_curio.backend.app.execution.sandbox_client._sandbox_session")
    def test_exec_timeout_value_passes_through_to_requests(self, mock_session):
        """Regression test: bumping SANDBOX_EXEC_TIMEOUT must reach the
        underlying `requests.post(timeout=...)` call so the wait actually
        gets that long."""
        mock_response = MagicMock()
        mock_response.json.return_value = {
            'stdout': [],
            'stderr': '',
            'output': {'path': 'art_x', 'dataType': 'dataframe'},
        }
        mock_session.post.return_value = mock_response

        self.client.post(
            '/processPythonCode',
            json={"code": "    return 1", "nodeType": "DATA_LOADING", "input": {}},
            headers=self._auth_headers(),
        )

        from utk_curio.backend.app.execution.node_exec import SANDBOX_EXEC_TIMEOUT
        _, kwargs = mock_session.post.call_args
        self.assertEqual(kwargs['timeout'], SANDBOX_EXEC_TIMEOUT)
        self.assertEqual(SANDBOX_EXEC_TIMEOUT, 600)

    @patch("utk_curio.backend.app.execution.sandbox_client._sandbox_session")
    def test_get_timeout_value_passes_through_to_requests(self, mock_session):
        mock_response = MagicMock()
        mock_response.json.return_value = {'data': '', 'dataType': 'str'}
        mock_response.raise_for_status = MagicMock()
        mock_session.get.return_value = mock_response

        self.client.get('/get?fileName=x', headers=self._auth_headers())

        from utk_curio.backend.app.api.routes import SANDBOX_GET_TIMEOUT
        _, kwargs = mock_session.get.call_args
        self.assertEqual(kwargs['timeout'], SANDBOX_GET_TIMEOUT)
        self.assertEqual(SANDBOX_GET_TIMEOUT, 300)

    # ---- Sandbox shared secret ---------------------------------------------

    @patch.dict(os.environ, {"CURIO_SANDBOX_TOKEN": "backend-side-token"})
    @patch("utk_curio.backend.app.execution.sandbox_client._sandbox_session")
    def test_exec_attaches_the_sandbox_token(self, mock_session):
        """The sandbox rejects /exec without it (sandbox/app/auth.py)."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            'stdout': [], 'stderr': '',
            'output': {'path': 'art_x', 'dataType': 'dataframe'},
        }
        mock_session.post.return_value = mock_response

        self.client.post(
            '/processPythonCode',
            json={"code": "    return 1", "nodeType": "DATA_LOADING", "input": {}},
            headers=self._auth_headers(),
        )

        _, kwargs = mock_session.post.call_args
        self.assertEqual(
            kwargs['headers']['X-Curio-Sandbox-Token'], "backend-side-token"
        )

    # ---- dev/116: connection keys ride the /exec body by name -------------

    def _exec_body(self, mock_session, code):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            'stdout': [], 'stderr': '',
            'output': {'path': 'art_x', 'dataType': 'dataframe'},
        }
        mock_session.post.return_value = mock_response
        self.client.post(
            '/processPythonCode',
            json={"code": code, "nodeType": "DATA_LOADING", "input": {}},
            headers=self._auth_headers(),
        )
        _, kwargs = mock_session.post.call_args
        return json.loads(kwargs['data'])

    @patch("utk_curio.backend.app.users.connection_keys.default_store")
    @patch("utk_curio.backend.app.execution.sandbox_client._sandbox_session")
    def test_secrets_named_in_the_code_ride_the_exec_body(self, mock_session, mock_store):
        """curio_secret("census") in the code -> the resolved value in the
        sandbox request and nowhere else; unknown names are simply absent."""
        store = MagicMock()
        store.resolve.return_value = {"census": "k3y-v4lue-9876"}
        mock_store.return_value = store
        body = self._exec_body(
            mock_session,
            '    key = curio_secret("census")\n    other = curio_secret("nope")\n    return 1',
        )
        self.assertEqual(body["secrets"], {"census": "k3y-v4lue-9876"})
        (_user_key, names), _ = store.resolve.call_args
        self.assertEqual(list(names), ["census", "nope"])

    @patch("utk_curio.backend.app.users.connection_keys.default_store")
    @patch("utk_curio.backend.app.execution.sandbox_client._sandbox_session")
    def test_no_secret_call_means_no_secrets_key_and_no_store_read(self, mock_session, mock_store):
        body = self._exec_body(mock_session, "    return 1")
        self.assertNotIn("secrets", body)
        mock_store.assert_not_called()

    @patch("utk_curio.backend.app.users.connection_keys.default_store")
    @patch("utk_curio.backend.app.execution.sandbox_client._sandbox_session")
    def test_store_failure_fails_open_without_a_secrets_key(self, mock_session, mock_store):
        mock_store.return_value.resolve.side_effect = RuntimeError("disk")
        body = self._exec_body(mock_session, '    return curio_secret("census")')
        self.assertNotIn("secrets", body)  # the sandbox names the missing key

    @patch.dict(os.environ, {"CURIO_SANDBOX_TOKEN": "backend-side-token"})
    @patch("utk_curio.backend.app.execution.sandbox_client._sandbox_session")
    def test_token_does_not_clobber_a_callers_own_headers(self, mock_session):
        """/exec sets Content-Type; the arrow path sets Accept."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            'stdout': [], 'stderr': '',
            'output': {'path': 'art_x', 'dataType': 'dataframe'},
        }
        mock_session.post.return_value = mock_response

        self.client.post(
            '/processPythonCode',
            json={"code": "    return 1", "nodeType": "DATA_LOADING", "input": {}},
            headers=self._auth_headers(),
        )

        _, kwargs = mock_session.post.call_args
        self.assertEqual(kwargs['headers']['Content-Type'], 'application/json')
        self.assertIn('X-Curio-Sandbox-Token', kwargs['headers'])

    @patch("utk_curio.backend.app.execution.sandbox_client._sandbox_session")
    def test_no_token_configured_sends_no_header(self, mock_session):
        """A bare `python -m backend.server` pairs with an unguarded sandbox."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            'stdout': [], 'stderr': '',
            'output': {'path': 'art_x', 'dataType': 'dataframe'},
        }
        mock_session.post.return_value = mock_response

        env = dict(os.environ)
        env.pop("CURIO_SANDBOX_TOKEN", None)
        with patch.dict(os.environ, env, clear=True):
            self.client.post(
                '/processPythonCode',
                json={"code": "    return 1", "nodeType": "DATA_LOADING", "input": {}},
                headers=self._auth_headers(),
            )

        _, kwargs = mock_session.post.call_args
        self.assertNotIn('X-Curio-Sandbox-Token', kwargs['headers'] or {})

    @patch("utk_curio.backend.app.execution.sandbox_client._sandbox_session")
    def test_sandbox_401_becomes_a_clear_error_not_a_500(self, mock_session):
        """A token mismatch must name its cause.

        Without this the /exec caller would hit `response.json()` on an error
        body and report 'sandbox returned non-JSON' plus a 500, which says
        nothing about the two processes disagreeing on the secret.
        """
        mock_response = MagicMock()
        mock_response.status_code = 401
        mock_session.post.return_value = mock_response

        resp = self.client.post(
            '/processPythonCode',
            json={"code": "    return 1", "nodeType": "DATA_LOADING", "input": {}},
            headers=self._auth_headers(),
        )

        self.assertEqual(resp.status_code, 502, resp.data)
        body = resp.get_json()
        self.assertEqual(body['error'], 'sandbox_unauthorized')
        self.assertEqual(body['path'], '/exec')
        self.assertIn('CURIO_SANDBOX_TOKEN', body['message'])

    @patch("utk_curio.backend.app.execution.sandbox_client._sandbox_session")
    def test_get_401_becomes_a_clear_error(self, mock_session):
        mock_response = MagicMock()
        mock_response.status_code = 401
        mock_session.get.return_value = mock_response

        resp = self.client.get('/get?fileName=x', headers=self._auth_headers())

        self.assertEqual(resp.status_code, 502, resp.data)
        self.assertEqual(resp.get_json()['error'], 'sandbox_unauthorized')


class TestMissingModuleReporting(unittest.TestCase):
    """A failed run says which library it was missing (#299).

    The response field is what turns a raw ``ModuleNotFoundError`` into an
    offer to install the thing. Mocked at the sandbox session so the claim
    under test is the ROUTE's - that it reads the traceback, gates on the right
    signal, and does not leak onto paths where an install button would be
    useless.
    """

    @classmethod
    def setUpClass(cls):
        cls.client = app.test_client()
        cls._user_patch = patch(
            "utk_curio.backend.app.users.dependencies.get_current_user",
            return_value=MagicMock(is_guest=False),
        )
        cls._user_patch.start()

    @classmethod
    def tearDownClass(cls):
        cls._user_patch.stop()

    def _auth_headers(self):
        return {"Authorization": "Bearer test-token"}

    def _run(self, mock_session, *, stderr, path, route="/processPythonCode"):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "stdout": [], "stderr": stderr,
            "output": {"path": path, "dataType": "dataframe"},
        }
        mock_session.post.return_value = mock_response
        # The premise, stated rather than assumed of the environment: nothing
        # installed provides sklearn (model.scout.weather-gnn@1 installs scikit-learn).
        with patch(
            "utk_curio.backend.app.packages.infrastructure.pip_runner.distributions_for_module",
            return_value=[],
        ):
            resp = self.client.post(
                route,
                json={"code": "    import sklearn", "nodeType": "PYTHON_COMPUTATION",
                      "input": {}},
                headers=self._auth_headers(),
            )
        return resp.get_json()

    @patch("utk_curio.backend.app.execution.sandbox_client._sandbox_session")
    def test_a_failed_run_names_the_missing_library(self, mock_session):
        body = self._run(
            mock_session,
            stderr="ModuleNotFoundError: No module named 'sklearn'",
            path="",
        )
        self.assertEqual(body["missingModule"]["module"], "sklearn")
        self.assertEqual(body["missingModule"]["distribution"], "scikit-learn")
        self.assertTrue(body["missingModule"]["installable"])
        # The traceback is still reported in full: the notice is additional, not
        # a replacement for what the user was already shown.
        self.assertIn("ModuleNotFoundError", body["stderr"])

    @patch("utk_curio.backend.app.execution.sandbox_client._sandbox_session")
    def test_no_install_is_offered_to_a_caller_who_may_not_install(
        self, mock_session,
    ):
        # An Install button the libraries route would refuse is a dead end
        # (#309): name the library, and say why it cannot be installed here.
        from utk_curio.backend import config

        guest = patch(
            "utk_curio.backend.app.users.dependencies.get_current_user",
            return_value=MagicMock(is_guest=True),
        )
        with guest, patch.object(config, "CURIO_NO_AUTH", False):
            body = self._run(
                mock_session,
                stderr="ModuleNotFoundError: No module named 'sklearn'",
                path="",
            )
        self.assertEqual(body["missingModule"]["distribution"], "scikit-learn")
        self.assertFalse(body["missingModule"]["installable"])
        self.assertEqual(body["missingModule"]["reason"], "install-disabled")
        self.assertIn("guest", body["missingModule"]["detail"].lower())

    @patch("utk_curio.backend.app.execution.sandbox_client._sandbox_session")
    def test_a_successful_run_reports_nothing_even_with_that_text_on_stderr(
        self, mock_session
    ):
        # Failure is an EMPTY output path, not a non-empty stderr - warnings
        # land there too, and a node that printed the phrase while succeeding
        # must not be offered an install.
        body = self._run(
            mock_session,
            stderr="ModuleNotFoundError: No module named 'sklearn'",
            path="art_x",
        )
        self.assertIsNone(body["missingModule"])

    @patch("utk_curio.backend.app.execution.sandbox_client._sandbox_session")
    def test_an_ordinary_failure_reports_nothing(self, mock_session):
        body = self._run(
            mock_session, stderr="ValueError: not a number", path="",
        )
        self.assertIsNone(body["missingModule"])

    @patch("utk_curio.backend.app.execution.sandbox_client._sandbox_session")
    def test_the_javascript_route_never_carries_the_field(self, mock_session):
        # The libraries route answers 501 for kind "js", so a button there
        # could only ever fail.
        body = self._run(
            mock_session,
            stderr="ModuleNotFoundError: No module named 'sklearn'",
            path="",
            route="/processJavaScriptCode",
        )
        self.assertNotIn("missingModule", body)


if __name__ == "__main__":
    unittest.main()
