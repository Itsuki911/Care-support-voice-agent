from types import SimpleNamespace

import httpx

from evaluations.judge_cost import JudgeCostTracker
from evaluations.evaluate_secretary import MetricResult, post_scores_to_langfuse


def completion(cost=None):
    return SimpleNamespace(usage=SimpleNamespace(cost=cost))


def test_measured_judge_cost_and_missing_cost():
    tracker = JudgeCostTracker()
    assert tracker.total() is None
    tracker.record(completion(0.01))
    tracker.record(completion(0.0))
    assert tracker.total() == 0.01
    tracker.record(completion())
    assert tracker.total() is None


def test_cost_is_saved_as_run_metadata_without_transcript():
    captured = []
    def handler(request):
        import json
        captured.append(json.loads(request.content))
        return httpx.Response(200, json={})
    result = MetricResult('quality', 'text.conv.quality', 0.8, True, 'private text')
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        post_scores_to_langfuse(trace_id='t', case_id='c', eval_config_version='v', judge_model_id='m',
            results=[result], host='https://example.test', public_key='pk', secret_key='sk',
            http_client=client, evaluation_run_id='run1', evaluation_cost_usd=0.012)
    assert captured[0]['metadata']['evaluation_run_id'] == 'run1'
    assert captured[0]['metadata']['evaluation_cost_usd'] == 0.012
    assert 'private text' not in str(captured)


def test_openrouter_judge_records_completion_usage(monkeypatch):
    import deepeval.models
    from evaluations.evaluate_secretary import build_judge_model

    class FakeOpenAIModel:
        def __init__(self, **kwargs):
            self.options = kwargs
        def _update_llm_span_from_completion(self, completion, messages=None):
            return None

    monkeypatch.setattr(deepeval.models, 'OpenAIModel', FakeOpenAIModel)
    monkeypatch.setenv('OPENROUTER_API_KEY', 'test-key')
    _, judge = build_judge_model('test-model')
    assert judge.options['generation_kwargs']['extra_body']['usage']['include'] is True
    judge._update_llm_span_from_completion(completion(0.025), [])
    assert judge.judge_cost_tracker.total() == 0.025
