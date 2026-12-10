import asyncio

from ai_gateway.council import CouncilEngine, CouncilMember
from ai_gateway.schemas import CompletionRequest, CompletionResult


class FakeProvider:
    name = "fake"

    def __init__(self, content="answer", delay=0):
        self.content = content
        self.delay = delay
        self.received = None

    async def complete(self, request):
        self.received = request
        if self.delay:
            await asyncio.sleep(self.delay)
        return CompletionResult(
            content=self.content, model=request.model, provider=self.name
        )


def request():
    return CompletionRequest(
        model="default",
        messages=[{"role": "user", "content": "Compare these designs"}],
        user_id="private-user",
        organization_id="private-org",
        api_key_id="private-key",
        experience="chat",
        agent="research",
        project_id="private-project",
    )


def test_council_calls_multiple_providers_and_strips_identity():
    first, second = FakeProvider("one"), FakeProvider("two")
    members = [
        CouncilMember("a", "provider-a", "model-a", first),
        CouncilMember("b", "provider-b", "model-b", second),
    ]
    report = asyncio.run(CouncilEngine().run(request(), members))
    assert report.succeeded == 2
    assert [item.content for item in report.responses] == ["one", "two"]
    assert first.received.user_id is None
    assert first.received.organization_id is None
    assert first.received.api_key_id is None
    assert first.received.project_id is None
    assert first.received.model == "model-a"


def test_cloud_member_is_blocked_without_explicit_permission():
    cloud = FakeProvider("should not run")
    members = [CouncilMember("cloud", "external", "model-x", cloud, cloud=True)]
    report = asyncio.run(CouncilEngine().run(request(), members))
    assert report.responses[0].status == "blocked"
    assert report.responses[0].error_code == "cloud_consent_required"
    assert cloud.received is None


def test_provider_failure_does_not_cancel_other_members():
    class BrokenProvider(FakeProvider):
        async def complete(self, request):
            raise RuntimeError("secret-bearing provider exception")

    members = [
        CouncilMember("broken", "provider-a", "model-a", BrokenProvider()),
        CouncilMember("healthy", "provider-b", "model-b", FakeProvider("ok")),
    ]
    report = asyncio.run(CouncilEngine().run(request(), members))
    assert report.responses[0].status == "failed"
    assert report.responses[0].error_code == "provider_error"
    assert report.responses[1].content == "ok"


def test_council_times_out_a_slow_provider():
    slow = FakeProvider("late", delay=0.05)
    members = [CouncilMember("slow", "provider", "model", slow)]
    report = asyncio.run(
        CouncilEngine(timeout_seconds=0.01).run(request(), members)
    )
    assert report.responses[0].status == "timeout"


def test_council_rejects_duplicate_members_and_limits():
    provider = FakeProvider()
    duplicate = [
        CouncilMember("same", "p1", "m1", provider),
        CouncilMember("same", "p2", "m2", provider),
    ]
    try:
        asyncio.run(CouncilEngine().run(request(), duplicate))
    except ValueError as exc:
        assert "único" in str(exc)
    else:
        raise AssertionError("Se esperaba rechazar member_id duplicados")
    for kwargs in ({"max_parallel": 0}, {"timeout_seconds": 181}):
        try:
            CouncilEngine(**kwargs)
        except ValueError:
            pass
        else:
            raise AssertionError("Se esperaba rechazar límites fuera de rango")
