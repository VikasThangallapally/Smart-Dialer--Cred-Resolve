from app.dialer.predictive_pacing import PacingInput, PredictivePacingEngine


def test_low_answer_rate_recommends_more_additional_calls():
    engine = PredictivePacingEngine()

    result = engine.recommend(
        PacingInput(
            available_agents=10,
            connected_calls=0,
            ringing_calls=0,
            answer_rate=0.20,
            average_talk_time=90,
            call_setup_time=10,
        )
    )

    assert result["recommended_calls"] >= 10
    assert result["answer_rate"] == 0.20
    assert "answer rate" in result["reason"]


def test_high_answer_rate_with_long_talk_time_is_more_conservative():
    engine = PredictivePacingEngine()

    low_answer_result = engine.recommend(
        PacingInput(10, 2, 1, 0.20, 60, 10)
    )
    high_answer_result = engine.recommend(
        PacingInput(10, 2, 1, 0.90, 180, 10)
    )

    assert high_answer_result["recommended_calls"] < low_answer_result["recommended_calls"]


def test_connected_and_ringing_calls_reduce_capacity():
    result = PredictivePacingEngine().recommend(
        PacingInput(5, connected_calls=2, ringing_calls=1, answer_rate=0.5, average_talk_time=90, call_setup_time=30)
    )

    assert result["recommended_calls"] == 2
    assert "2 agent slots remain" in result["reason"]


def test_unhealthy_provider_returns_zero():
    result = PredictivePacingEngine().recommend(
        PacingInput(5, 0, 0, 0.5, 90, 30, provider_healthy=False)
    )

    assert result["recommended_calls"] == 0
    assert result["reason"] == "Provider is unhealthy"


def test_recent_campaign_rate_is_used_and_no_agents_returns_zero():
    result = PredictivePacingEngine().recommend(
        PacingInput(
            available_agents=0,
            connected_calls=0,
            ringing_calls=0,
            answer_rate=0.8,
            average_talk_time=90,
            call_setup_time=30,
            recent_answer_rate=0.3,
            recent_calls_started=20,
            recent_calls_answered=6,
        )
    )

    assert result["recommended_calls"] == 0
    assert result["answer_rate"] == 0.3
    assert "No available agents" in result["reason"]


def test_recent_campaign_counts_are_used_when_rate_is_not_provided():
    result = PredictivePacingEngine().recommend(
        PacingInput(
            available_agents=5,
            connected_calls=0,
            ringing_calls=0,
            answer_rate=0.50,
            average_talk_time=90,
            call_setup_time=30,
            recent_calls_started=10,
            recent_calls_answered=2,
        )
    )

    assert result["answer_rate"] == 0.35
    assert "smoothed historical rate 0.50 with recent rate 0.20" in result["reason"]


def test_historical_rate_is_used_without_recent_campaign_data():
    result = PredictivePacingEngine().recommend(
        PacingInput(5, 0, 0, 0.60, 90, 30)
    )

    assert result["answer_rate"] == 0.60
    assert "historical answer rate was used" in result["reason"]
