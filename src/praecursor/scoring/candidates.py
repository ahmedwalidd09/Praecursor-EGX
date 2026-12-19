"""Daily research shortlist, separate from price-source confidence and model probability."""
from collections import Counter
from dataclasses import replace
from math import isfinite

from praecursor.scoring.shortlist_sectors import shortlist_sector

SHORTLIST_POLICY = "verified-egp-v2"
REPEAT_PREFERENCE_LIMIT = 2
MAX_SETUP_GAP = 5.0
MIN_PRICE_EGP = .20
MIN_TURNOVER_EGP = 250_000


def technical_exclusion(quality, close, turnover, score, target, stop, source_status, limit_up):
    if any(v is None or not isfinite(float(v)) for v in (close, turnover, score, target, stop)):
        return "Missing price, turnover or plan levels"
    if score <= 0:
        return "No positive next-day setup score"
    if quality is None or not isfinite(quality) or quality < 80:
        return "Insufficient price history or quality"
    if close < MIN_PRICE_EGP:
        return "Reference close below EGP 0.20"
    if turnover < MIN_TURNOVER_EGP:
        return "Average turnover below EGP 250,000"
    if not 0 < stop < close < target:
        return "Invalid levels for the reference close"
    if source_status.startswith("Source disagreement"):
        return "Latest close disagrees across sources"
    if limit_up == 1:
        return "Closed at its upper price limit"
    return None


def _prefer_comparable_newcomers(eligible, chosen, previous):
    """Exchange the weakest excess repeats only when a close substitute exists."""
    repeats = [r for r in chosen if r.symbol in previous]
    if len(repeats) <= REPEAT_PREFERENCE_LIMIT:
        return
    sectors = Counter(shortlist_sector(r) for r in chosen)
    taken = {r.symbol for r in chosen}
    for old in reversed(repeats[REPEAT_PREFERENCE_LIMIT:]):
        old_sector = shortlist_sector(old)
        for new in eligible:
            if new.next_day_score < old.next_day_score - MAX_SETUP_GAP:
                break
            if new.symbol in previous or new.symbol in taken:
                continue
            sector = shortlist_sector(new)
            if sector and sector not in ("General", old_sector) and sectors[sector] >= 2:
                continue
            chosen[chosen.index(old)] = new
            sectors[old_sector] -= 1
            sectors[sector] += 1
            taken.add(new.symbol)
            break
    chosen.sort(key=lambda r: (-r.next_day_score, r.symbol))


def select_daily_candidates(results, *, currencies, count=5, prior=None):
    eligible, reviewed = [], []
    for item in results:
        currency = currencies[item.symbol]
        status = currency["status"]
        exclusion = None
        if status != "verified":
            exclusion = {
                "unknown": "Quote currency unverified",
                "stale": "Quote currency evidence expired",
                "conflicting": "Quote currency sources disagree",
            }[status]
        elif currency["currency"] != "EGP":
            exclusion = f"{currency['currency']} quote · outside the EGP shortlist"
        else:
            prediction = item.next_day_prediction
            score = item.opportunity_score
            values = score.indicator_values
            exclusion = technical_exclusion(item.data_quality_score, score.latest_close,
                values.get("AvgTurnover20"), prediction.score, prediction.target_price,
                prediction.stop_loss_price, item.source_status, values.get("ClosedAtLimitUp"))
        evidence = dict(currency, policy=SHORTLIST_POLICY, exclusion=exclusion, sector=shortlist_sector(item))
        if prior is not None:
            evidence.update(prior_session=prior[0], repeat=item.symbol in prior[1])
        item = replace(item, shortlist=evidence, candidate_rank=None,
                       selection_reasons=(), override_next_day_label=None)
        reviewed.append(item)
        if exclusion is None:
            eligible.append(item)

    eligible.sort(key=lambda r: (-r.next_day_score, r.symbol))
    chosen, sectors = [], Counter()
    # Prefer a spread of sectors; fill remaining slots if the eligible universe is narrow.
    for item in eligible:
        sector = shortlist_sector(item)
        if sector and sector != "General" and sectors[sector] >= 2:
            continue
        chosen.append(item)
        sectors[sector] += 1
        if len(chosen) == count:
            break
    if len(chosen) < count:
        chosen_symbols = {item.symbol for item in chosen}
        chosen.extend(item for item in eligible if item.symbol not in chosen_symbols)
    chosen = chosen[:count]
    if prior is not None:
        _prefer_comparable_newcomers(eligible, chosen, prior[1])
    replacements = {}
    for rank, item in enumerate(chosen, 1):
        p = item.next_day_prediction
        score = item.opportunity_score
        v = score.indicator_values
        rr = (p.target_price - score.latest_close) / (score.latest_close - p.stop_loss_price)
        reasons = [f"Setup score {p.score:.1f}/100; among the strongest eligible setups today",
                   f"Reference reward/risk {rr:.2f}x; average turnover EGP {v['AvgTurnover20']:,.0f}"]
        if v.get("Breakout20") == 1:
            reasons.append("Close broke the previous 20-session high")
        elif v.get("EMA20", float("inf")) < score.latest_close:
            reasons.append("Close is above its 20-session EMA")
        elif v.get("RelVolume20", 0) >= 1:
            reasons.append(f"Volume is {v['RelVolume20']:.2f}x its 20-session average")
        else:
            reasons.append("Relative shortlist selection; no strong trend confirmation")
        if prior is not None:
            prefix = "Repeat from" if item.shortlist["repeat"] else "New versus"
            reasons.append(f"{prefix} {prior[0]}")
        replacements[item.symbol] = replace(item, candidate_rank=rank,
            selection_reasons=tuple(reasons), override_next_day_label=f"Daily Candidate #{rank}")
    return [replacements.get(item.symbol, item) for item in reviewed]
