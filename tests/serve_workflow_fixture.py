"""Disposable UI walkthrough server. All model/science providers are labelled fixtures."""

import json
import os
from pathlib import Path
import shutil
import sys
from unittest.mock import patch

from test_agents import AgentTests
from test_live import FakeProviders
from binder_studio import providers, web
from binder_studio.decisions import recommend
from uuid import uuid4


def main():
    fixture = AgentTests()
    fixture.setUp()
    try:
        proposal = dict(
            fixture.answer,
            action="run_design",
            sampling_temperature=0.2,
            checks=[],
            members=[],
            seeds=[],
            blocker="",
            decision_test=dict(
                measurement="Compare all-sample folding and intended-site contacts with the previous round.",
                if_supported="Repeat with a new seed",
                otherwise="Change the hotspot patch",
            ),
            summary="Fixture decision: test one backbone and two sequences.",
        )
        campaign = fixture.store.get(fixture.key)
        fixture.store.rename(
            fixture.key, campaign["version"], "Fixture workflow verification"
        )
        shutil.copyfile(
            Path(fixture.temp.name) / "db", Path(fixture.temp.name) / "campaigns.sqlite"
        )
        fake = FakeProviders()

        def model(body, timeout):
            import time

            time.sleep(
                0.4
            )  # Make actual in-flight UI state observable in this fixture.
            is_decision = (
                body["response_format"]["json_schema"]["name"] == "binder_decision"
            )
            answer = (
                proposal
                if is_decision
                else dict(
                    fixture.answer,
                    action="discuss",
                    summary="Fixture discussion: the saved proposal stays available.",
                )
            )
            return dict(
                choices=[
                    dict(finish_reason="stop", message={"content": json.dumps(answer)})
                ],
                usage={},
            )

        with (
            # Local tools are fixture implementations too; the dev extra need not install ML weights.
            patch(
                "binder_studio.readiness.installation_checks",
                return_value=[dict(name="Fixture tools", ready=True)],
            ),
            patch.object(providers, "mpnn_location"),
            patch.object(providers, "json_request", fake.json_request),
            patch.object(providers, "generation_body", fake.generation_body),
            patch.object(providers, "prepare_generated", fake.prepare_generated),
            patch.object(
                providers,
                "design_sequences",
                lambda *args, **kw: fake.design_sequences(*args),
            ),
            patch.object(providers, "target_sequence", fake.target_sequence),
            patch.object(providers, "score_prediction", fake.score_prediction),
            patch("binder_studio.agents.call_model", model),
        ):
            os.environ["STUDIO_AGENT_CONFIG"] = str(fixture.profile_path)
            print("FIXTURE_WORKSPACE=" + fixture.temp.name, flush=True)
            sys.argv = [
                "binder_studio.web",
                "--workspace",
                fixture.temp.name,
                "--port",
                os.environ.get("STUDIO_TEST_PORT", "8768"),
            ]
            web.main()
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    main()
