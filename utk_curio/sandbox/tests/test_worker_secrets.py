"""dev/116 — ``curio_secret("<name>")`` in the in-process worker.

The value reaches node code only through the injected callable: not through
``os.environ``, not through a namespace dict, and never back out in stdout or
stderr un-redacted.
"""
import unittest

from utk_curio.sandbox.app.worker import _worker_init, execute_code
from utk_curio.sandbox.util.secrets import MAX_SECRETS, make_curio_secret, shape_secrets

VALUE = "k3y-v4lue-9876-abcdef"
#: A fake key with characters a URL escapes, and a fake one under 8 characters.
ESCAPED_VALUE = "k3y+v4lue/9876=abcdef"
SHORT_VALUE = "k3y4"


class TestSecretResolver(unittest.TestCase):

    def test_shape_drops_anything_but_valid_name_to_string(self):
        raw = {"census": VALUE, "Bad Name": "x" * 10, "empty": "", "num": 12, 7: "seven",
               "long": "x" * 5000}
        self.assertEqual(shape_secrets(raw), {"census": VALUE})
        self.assertEqual(shape_secrets(None), {})
        self.assertEqual(shape_secrets(["census"]), {})
        many = {f"k{i}": VALUE for i in range(MAX_SECRETS + 5)}
        self.assertEqual(len(shape_secrets(many)), MAX_SECRETS)

    def test_callable_contract_and_no_value_in_repr(self):
        resolver = make_curio_secret({"census": VALUE})
        self.assertEqual(resolver("census"), VALUE)
        with self.assertRaises(RuntimeError) as ctx:
            resolver("noaa")
        self.assertIn("'noaa'", str(ctx.exception))
        self.assertIn("API Settings, API keys", str(ctx.exception))
        self.assertNotIn(VALUE, repr(resolver))
        self.assertFalse(hasattr(resolver, "__dict__"))


class TestWorkerInjection(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _worker_init()
        from utk_curio.sandbox.util.db import init_db
        init_db()

    def _run(self, code, secrets):
        return execute_code(code, "", "PYTHON_COMPUTATION", "", save_dataset=False, secrets=secrets)

    def test_value_reaches_the_code_through_the_callable_only(self):
        code = (
            '    assert "census" not in str(os.environ)\n'
            f'    assert "{VALUE}" not in str(os.environ)\n'
            '    assert "secrets" not in globals()\n'
            '    return len(curio_secret("census"))\n'
        )
        result = self._run(code, {"census": VALUE})
        self.assertEqual(result["stderr"], "")
        self.assertEqual(result["output"]["dataType"], "int")

    def test_missing_name_is_the_nodes_error_with_the_key_named(self):
        result = self._run('    return curio_secret("noaa")\n', {"census": VALUE})
        self.assertIn("'noaa'", result["stderr"])
        self.assertIn("API Settings, API keys", result["stderr"])
        result = self._run('    return curio_secret("noaa")\n', None)
        self.assertIn("'noaa'", result["stderr"])

    def test_a_printed_or_raised_value_is_redacted_on_the_way_out(self):
        code = (
            '    print("key is", curio_secret("census"))\n'
            '    raise RuntimeError("bad key " + curio_secret("census"))\n'
        )
        result = self._run(code, {"census": VALUE})
        self.assertNotIn(VALUE, "\n".join(result["stdout"]))
        self.assertNotIn(VALUE, result["stderr"])
        self.assertIn("«redacted:census»", result["stdout"][0])
        self.assertIn("«redacted:census»", result["stderr"])

    def test_stderr_holds_no_key_in_any_form_the_redactor_reads(self):
        """What a node wrote to stderr, its traceback among it, is kept by
        the rule a kept text is, as the isolated child's: a key a URL
        escaped twice, and one under 8 characters where it stands whole,
        are in no form the redactor reads."""
        from utk_curio.common import redaction

        code = (
            '    from urllib.parse import quote\n'
            '    twice = quote(quote(curio_secret("census"), safe=""), safe="")\n'
            '    raise ValueError("refused https://api.example.org/a?k=" + curio_secret("short") + "&next=" + twice)\n'
        )
        result = self._run(code, {"census": ESCAPED_VALUE, "short": SHORT_VALUE})
        self.assertTrue(result["stderr"])
        self.assertFalse(redaction.holds(result["stderr"], [ESCAPED_VALUE, SHORT_VALUE]), result["stderr"][-400:])

    def test_stderr_that_holds_no_key_keeps_its_traceback(self):
        result = self._run('    raise ValueError("bad input")\n', {"census": ESCAPED_VALUE})
        self.assertIn("Traceback (most recent call last)", result["stderr"])
        self.assertIn("ValueError: bad input", result["stderr"])

    def test_stdout_holds_no_key_in_any_form_the_redactor_reads(self):
        """What a node printed is kept a line at a time by the rule a kept
        text is (step 5.37): a key a URL escaped twice, and one under 8
        characters where it stands whole, are in no form the redactor reads,
        and only the line that held the escaped key is replaced whole."""
        from utk_curio.common import redaction

        code = (
            '    from urllib.parse import quote\n'
            '    print("first line")\n'
            '    print("next=" + quote(quote(curio_secret("census"), safe=""), safe=""))\n'
            '    print("the pin is", curio_secret("short"), "here")\n'
            '    print("last line")\n'
            '    return 1\n'
        )
        result = self._run(code, {"census": ESCAPED_VALUE, "short": SHORT_VALUE})
        self.assertEqual(result["stderr"], "")
        printed = "\n".join(result["stdout"])
        self.assertFalse(redaction.holds(printed, [ESCAPED_VALUE, SHORT_VALUE]), result["stdout"])
        self.assertEqual(
            result["stdout"],
            ["first line", "«redacted:census»", "the pin is «redacted:short» here", "last line"],
        )

    def test_a_long_output_is_kept_line_by_line(self):
        """Each line's escapes are read within a budget of its own: a long
        output whose escapes, read whole, would take more than the budget
        keeps every line."""
        code = (
            '    line = "a " + chr(92) + chr(34) + "b %41 &amp; c+d " + chr(92) + "n end"\n'
            '    for _ in range(60000):\n'
            '        print(line)\n'
            '    return 1\n'
        )
        result = self._run(code, {"census": ESCAPED_VALUE})
        self.assertEqual(result["stderr"], "")
        self.assertEqual(len(result["stdout"]), 60000)
        self.assertEqual(set(result["stdout"]), {"a " + chr(92) + '"b %41 &amp; c+d ' + chr(92) + "n end"})

    def test_exec_route_threads_secrets_and_ignores_bad_shapes(self):
        from utk_curio.sandbox.app import app

        client = app.test_client()
        response = client.post("/exec", json={
            "code": '    return len(curio_secret("census"))\n',
            "file_path": "", "nodeType": "PYTHON_COMPUTATION", "dataType": "",
            "session_id": None, "save_dataset": False,
            "secrets": {"census": VALUE, "Bad Name": "zzz"},
        })
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["stderr"], "")
        self.assertEqual(data["output"]["dataType"], "int")
        for bad in (["census"], "census", 5):
            response = client.post("/exec", json={
                "code": '    return 1\n', "file_path": "", "nodeType": "PYTHON_COMPUTATION",
                "dataType": "", "session_id": None, "save_dataset": False, "secrets": bad,
            })
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.get_json()["stderr"], "")


if __name__ == "__main__":
    unittest.main()
