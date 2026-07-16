from regime import RegimeClassifier

def test_expiry_override():
    config = {
        "regime": {
            "require_clean_regime": True,
            "expiry_dte_threshold": 1
        }
    }
    classifier = RegimeClassifier(config)
    
    # Expiry day should override even if day_quality is range or event today is set
    res = classifier.classify(
        day_quality="RANGE",
        vix=15.0,
        is_expiry_day=True,
        event_today="ELECTION"
    )
    assert res.regime == "EXPIRY"
    assert res.sit_out is False

def test_pre_event_sit_out():
    config = {
        "regime": {
            "pre_event_days": 3,
            "sit_out_pre_event": True
        }
    }
    classifier = RegimeClassifier(config)
    
    # Pre-event within threshold should sit out
    res = classifier.classify(
        day_quality="TRENDING",
        days_to_next_event=2
    )
    assert res.regime == "PRE_EVENT"
    assert res.sit_out is True
    assert len(res.allowed_strategies) == 0

def test_trending_low_vix():
    config = {
        "regime": {
            "low_vix_threshold": 16.0
        }
    }
    classifier = RegimeClassifier(config)
    
    # Trending with low VIX (e.g. 14.0) should select low-vol grind strategies
    res = classifier.classify(
        day_quality="TRENDING",
        vix=14.0
    )
    assert res.regime == "TRENDING"
    # _DIRECTIONAL_LOWVOL includes VWAP_Reversion, etc. Let's make sure it has VWAP_Reversion
    assert "VWAP_Reversion" in res.allowed_strategies

def test_unclear_requires_clean():
    config = {
        "regime": {
            "require_clean_regime": True
        }
    }
    classifier = RegimeClassifier(config)
    
    # Choppy/unclear day with require_clean_regime = True should stand down
    res = classifier.classify(
        day_quality="CHOPPY",
        vix=15.0
    )
    assert res.regime == "UNCLEAR"
    assert res.clean is False
    assert res.sit_out is True
