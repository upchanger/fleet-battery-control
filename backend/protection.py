def calculate_adaptive_cutoff(soh: float, rul: int, temp_rise: float, usage_profile: str = "balanced") -> dict:
    """
    Adaptive Battery Protection Engine (Rule-Based)
    Based on electrochemical aging physics of Li-ion batteries.
    High SoC + high temperature accelerates cathode stress and SEI growth.
    
    Args:
        soh: State of Health as a fraction (0.0–1.0)
        rul: Remaining Useful Life in cycles
        temp_rise: Temperature rise above ambient (degrees C) during charge cycle
        usage_profile: 'commute', 'long_trip', or 'balanced'
    """
    soh_pct = soh * 100

    # ── 1. Alert level based on SOH ──────────────────────────────────────────
    if soh_pct >= 80:
        alert_level = "good"
    elif soh_pct >= 70:
        alert_level = "warning"
    else:
        alert_level = "critical"

    # Escalate alert if RUL is very low
    if rul < 20 and alert_level == "good":
        alert_level = "warning"
    if rul < 5:
        alert_level = "critical"

    # ── 2. Baseline cutoff by usage profile ──────────────────────────────────
    warnings = []
    if usage_profile == "commute":
        cutoff = 80.0
    elif usage_profile == "long_trip":
        cutoff = 95.0
        warnings.append("Extended high-voltage charging active for trip mode. Limit frequency to prevent degradation.")
    else:  # balanced
        cutoff = 90.0

    # ── 3. SOH-tiered cutoff (primary degradation guard) ─────────────────────
    # NOTE: temp_rise is temperature RISE above ambient (not absolute temp).
    # An 8°C rise above ~25°C ambient means the cell is at ~33°C — already
    # approaching the stress zone for lithium plating.
    is_high_temp = temp_rise > 8.0
    is_aging = soh_pct < 85.0
    is_critical_soh = soh_pct < 70.0
    is_low_rul = rul < 10

    if is_critical_soh:
        # Critically degraded cells: cathode is structurally strained.
        # Charging to high SoC accelerates capacity loss dramatically.
        cutoff = min(cutoff, 80.0)
        warnings.append(
            f"CRITICAL DEGRADATION: SOH is {soh_pct:.1f}%. "
            "Charging above 80% strongly accelerates irreversible capacity loss. "
            "Plan for immediate replacement."
        )

    elif is_aging:
        # Aging but not critical: moderate protective cutoff
        cutoff = min(cutoff, 85.0)
        warnings.append(
            f"Aging alert: Battery SOH {soh_pct:.1f}% < 85%. "
            "Recommend charging to max 85% to slow degradation."
        )

    # ── 4. Temperature adjustments (stacked on top of SOH guard) ─────────────
    if is_high_temp and is_aging:
        # Aging battery + thermal stress: high risk of lithium plating at high SoC
        cutoff = min(cutoff, 75.0)
        warnings.append(
            f"THERMAL + AGING ALERT: temp rise {temp_rise:.1f}°C on degraded battery. "
            "Cutoff capped at 75%. Avoid fast charging until cell cools."
        )
    elif is_high_temp:
        # Healthy battery but warm: limit peak SoC to reduce cathode expansion stress
        cutoff = min(cutoff, 82.0)
        warnings.append(
            f"Thermal alert: Temp rise {temp_rise:.1f}°C detected. "
            "Charging cutoff restricted to 82% to protect cells."
        )

    # ── 5. RUL urgency reduction ──────────────────────────────────────────────
    if is_low_rul:
        # Very few cycles left — every charge at high SoC wastes remaining life.
        cutoff = min(cutoff, cutoff - 5.0)
        cutoff = max(cutoff, 70.0)  # Never go below 70% (unusable)
        warnings.append(
            f"LOW RUL ALERT: Only {rul} cycles estimated remaining. "
            "Cutoff reduced by 5% to minimise further degradation."
        )

    # ── 6. Commute + rapid decay override ────────────────────────────────────
    if usage_profile == "commute" and rul < 50:
        cutoff = min(cutoff, 80.0)
        warnings.append(
            "Commute mode: Rapid capacity decay detected. Capped at 80%."
        )

    # Final clamp: cutoff must be between 70% and 95%
    cutoff = max(70.0, min(95.0, cutoff))

    return {
        "cutoff_percent": cutoff,
        "alert_level": alert_level,
        "warnings": warnings
    }

