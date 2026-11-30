"""Check provider-specific credential headers without real network access."""

import unittest
from unittest.mock import patch, Mock
from types import SimpleNamespace
from binder_studio import providers


class ProviderAuthTests(unittest.TestCase):
    def test_api_keys_use_their_documented_headers(self):
        response = SimpleNamespace(status_code=200)
        fake_requests = SimpleNamespace(request=Mock(return_value=response))
        with (
            patch.dict(
                "os.environ",
                {"BOLTZ_API_KEY": "fixture-boltz", "NVIDIA_API_KEY": "fixture-nvidia"},
            ),
            patch.dict("sys.modules", {"requests": fake_requests}),
        ):
            request = fake_requests.request
            providers.json_request("GET", providers.BOLTZ_URL, provider="boltz")
            self.assertEqual(
                request.call_args.kwargs["headers"], {"x-api-key": "fixture-boltz"}
            )
            providers.json_request("GET", providers.NVIDIA_URL, provider="nvidia")
            self.assertEqual(
                request.call_args.kwargs["headers"]["Authorization"],
                "Bearer fixture-nvidia",
            )
            providers.json_request(
                "POST",
                providers.NVIDIA_URL,
                provider="nvidia",
                timeout=330,
                poll_seconds=300,
            )
            self.assertEqual(
                request.call_args.kwargs["headers"]["nvcf-poll-seconds"], "300"
            )
            with self.assertRaisesRegex(ValueError, "client timeout"):
                providers.json_request(
                    "POST",
                    providers.NVIDIA_URL,
                    provider="nvidia",
                    timeout=60,
                    poll_seconds=300,
                )
            providers.json_request("GET", "https://example.org/signed-result")
            self.assertEqual(request.call_args.kwargs["headers"], {})
