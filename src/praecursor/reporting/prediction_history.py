"""Display saved next-session predictions and their verified, price-basis-matched results."""
from praecursor.analysis.outcomes import outcome_category
from praecursor.analysis.published_history import original_predictions


def prediction_history(conn):
    history = []
    for r in original_predictions(conn):
        rank = r["candidate_rank"]
        if rank not in range(1, 6):
            continue
        hit = r["next_day_hit"]
        status = "hit" if hit == 1 else "miss" if hit == 0 else (
            "pending" if r["next_day_status"] in (None, "pending") else "unverified")
        reference = r["latest_close"]

        def actual(change):
            return reference * (1 + change / 100) if reference is not None and change is not None else None

        plans = r.get("plans") or {}
        nd_plan = plans.get("next_day") if isinstance(plans, dict) else None
        shortlist = r.get("shortlist") or {}
        history.append(dict(
            run_id=r.get("run_id"),
            symbol=r["symbol"],
            company=r["company"],
            session=r["target_session"],
            feature_session=r.get("feature_session") or r.get("signal_date"),
            horizon="next_day",
            session_confirmed=r.get("resolved_session") is not None,
            resolved_session=r.get("resolved_session"),
            published_at=shortlist.get("as_of") or r["generated_at"],
            candidate_rank=rank,
            quote_currency=shortlist.get("currency"),
            selection_policy=shortlist.get("policy"),
            plan_version=nd_plan.get("policy") if isinstance(nd_plan, dict) else None,
            reference=reference,
            target=r["next_day_target"],
            stop=r.get("next_day_stop_loss"),
            actual_high=actual(r["next_day_max_return"]),
            actual_close=actual(r["next_day_return"]),
            close_change_pct=r["next_day_return"],
            status=status,
            trade_category=outcome_category(r["next_day_status"], r["next_day_net_return"]),
            net_return_pct=r["next_day_net_return"],
            outcome_status=r["next_day_status"] or "pending",
        ))
    history.sort(key=lambda r: r["candidate_rank"])
    return sorted(history, key=lambda r: r["session"], reverse=True)
