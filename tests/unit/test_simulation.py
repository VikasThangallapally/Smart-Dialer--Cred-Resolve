from simulation.answer_rate_model import AnswerRateModel
from simulation.run_simulation import run_scenario
from simulation.scenarios import default_scenarios


def test_answer_rate_model_is_deterministic():
    model = AnswerRateModel(0.5)

    outcomes = [model.answers_call(index, 0.5) for index in range(1, 11)]

    assert outcomes.count(True) == 5
    assert outcomes == [True, True, True, True, True, False, False, False, False, False]


def test_default_scenarios_include_requested_cases():
    scenarios = default_scenarios()

    assert len(scenarios) == 4
    assert scenarios[0].answer_rates == [0.20]
    assert scenarios[0].average_talk_times == [120]
    assert scenarios[1].answer_rates == [0.50]
    assert scenarios[1].average_talk_times == [90]
    assert scenarios[2].answer_rates == [0.70]
    assert scenarios[2].average_talk_times == [180]
    assert len(scenarios[3].answer_rates) > 1
    assert len(scenarios[3].average_talk_times) > 1


def test_scenario_run_returns_requested_metrics():
    summary = run_scenario(default_scenarios()[0])

    assert 0 <= summary["agent_utilization"] <= 1
    assert summary["calls_initiated"] >= 0
    assert summary["calls_connected"] >= 0
    assert summary["calls_failed"] >= 0
    assert len(summary["pacing_recommendations"]) == 4
    assert len(summary["safety_decisions"]) == 4
