import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from binder_studio.campaign import Campaigns
from binder_studio.web import handler


class ServerTests(unittest.TestCase):
    def test_without_any_examples_and_refuse_unrecognized_actions(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            store = Campaigns(work / "db")
            server = ThreadingHTTPServer(
                ("127.0.0.1", 0), handler(store, work, work / "absent")
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            url = f"http://127.0.0.1:{server.server_port}"

            def send(route, body):
                return urlopen(
                    Request(
                        url + route,
                        data=json.dumps(body).encode(),
                        headers={"Content-Type": "application/json"},
                    )
                )

            try:
                with urlopen(url + "/api/example") as response:
                    self.assertIsNone(json.load(response))
                with urlopen(url) as response:
                    self.assertIn("New campaign", response.read().decode())
                with send(
                    "/api/campaigns",
                    {
                        "case": {
                            "objective": "Read supplied data",
                            "rounds": [
                                {
                                    "label": "Once",
                                    "reason": "Check a record",
                                    "records": ["x"],
                                }
                            ],
                        },
                        "limits": {"rounds": 1, "requests": 1, "seconds": 30},
                    },
                ) as response:
                    state = json.load(response)
                with self.assertRaises(HTTPError) as failure:
                    send(
                        "/api/command",
                        {
                            "id": state["id"],
                            "version": state["version"],
                            "action": "run_af3",
                        },
                    )
                self.assertEqual(failure.exception.code, 400)
                failure.exception.close()
                self.assertEqual(store.get(state["id"]), state)
            finally:
                server.shutdown()
                server.server_close()
                thread.join()


if __name__ == "__main__":
    unittest.main()
