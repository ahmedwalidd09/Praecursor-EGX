"""Comprehensive unit tests for Phase 7B: conservative corporate-action candidate detection."""
from datetime import date, datetime, timezone
import json
import sqlite3

import pytest

from praecursor.analysis import verified_history
from praecursor.analysis.corporate_actions import (
    DEFAULT_MANIFEST,
    classify_disclosure_candidate,
    scan_disclosure_candidates,
    upsert_corporate_action,
)
from praecursor.analysis.data_quality import audit_data
from praecursor.analysis.weekly_report import build_weekly, format_weekly
from praecursor.collectors.egx_disclosures import SCHEMA as DISCLOSURE_SCHEMA
from praecursor.storage.schema import SCHEMA as STORAGE_SCHEMA
from tests.test_cloud_research import NOW, connection as weekly_connection, weekly_frame
from tools import manage_corporate_actions


def _row(
    *,
    event_id: str = "disclosureNews:100001",
    content_hash: str = "h1",
    symbol: str | None = "TEST",
    isin: str | None = "EGS12345C010",
    published_at: str = "2026-12-02T10:00:00+00:00",
    known_at: str = "2026-12-02T10:05:00Z",
    event_type: str = "other",
    title: str = "",
    title_ar: str = "",
    body: str = "",
    body_ar: str = "",
    source_url: str = "https://beta.egx.com.eg/en/media-center?tab=disclosure&newsCode=100001&openNewsDetails=1",
    facts_json: str = "{}",
    raw_json: str = "{}",
) -> dict:
    return {
        "event_id": event_id,
        "content_hash": content_hash,
        "symbol": symbol,
        "isin": isin,
        "published_at": published_at,
        "first_seen_at": known_at,
        "known_at": known_at,
        "event_type": event_type,
        "title": title,
        "title_ar": title_ar,
        "body": body,
        "body_ar": body_ar,
        "source_url": source_url,
        "facts_json": facts_json,
        "raw_json": raw_json,
    }


def _insert_rows(conn: sqlite3.Connection, rows: list[dict]) -> None:
    conn.executemany(
        """
        INSERT INTO disclosure_events (
            event_id, content_hash, symbol, isin, published_at, first_seen_at, known_at,
            event_type, title, title_ar, body, body_ar, source_url, facts_json, raw_json
        ) VALUES (
            :event_id, :content_hash, :symbol, :isin, :published_at, :first_seen_at, :known_at,
            :event_type, :title, :title_ar, :body, :body_ar, :source_url, :facts_json, :raw_json
        )
        """,
        rows,
    )


def test_real_english_and_arabic_stock_dividend_fixtures():
    # Stage 3 structured stock dividend (EASB 299009 style)
    cand, rejected = classify_disclosure_candidate(
        _row(
            event_id="disclosureNews:299009",
            symbol="EASB",
            isin="EGS681D1C010",
            event_type="dividend",
            title="Egyptian Arabian ( Themar ) Company (EASB.CA) Declares a Stock Dividends",
            title_ar="المصرية العربية (ثمار) (EASB.CA) تعلن عن توزيع أسهم مجانية",
            body=(
                "Dividend: 1 Share for each 4 Underlying Shares | Listing Date: 02/12/2026 | "
                "Dividend (Due) Date: 16/12/2026 | Ex-Dividend Date: 17/12/2026 | Distribution Date: 17/12/2026"
            ),
            body_ar=(
                "قيمة التوزيع : بواقع 1 سهم مجاني لكل 4 أسهم أصلية | "
                "تاريخ نهاية الحق في التوزيع المجاني: 16/12/2026 | "
                "تاريخ التداول على السهم غير محمل بالحق :17/12/2026"
            ),
        )
    )
    assert rejected is None
    assert cand is not None
    assert cand["status"] == "candidate"
    assert cand["review_required"] is True
    assert cand["verified"] is False
    assert cand["action_type"] == "stock_dividend"
    assert cand["proposed_price_factor"] == pytest.approx(0.8)
    assert cand["extracted_effective_session"] == "2026-12-17"
    assert cand["reason"] == "stock_dividend_ratio_and_ex_date_detected"

    # Stage 1 Arabic-only marketNews filing (Arabic in title/body, empty title_ar/body_ar, Eastern Arabic digits + hamza variants)
    adri_cand, rejected = classify_disclosure_candidate(
        _row(
            event_id="marketNews:63864",
            symbol="ADRI",
            isin="EGS65091C010",
            published_at="2026-11-12T08:00:00+00:00",
            event_type="other",
            title="العنوان : اراب للتنمية والاستثمار العقاري (ADRI.CA) تقديم مستندات قيد اسهم زيادة راس المال المصدر ( اسهم مجانية )",
            body=(
                "من ٣٥,١٣٥,١٦٨ جنيه مصري الى ٤٥,٦٧٥,٧١٩ جنيه مصري بزيادة قدرها ١٠,٥٤٠,٥٥١ جنيه "
                "موزعة على عدد ٢١,٠٨١,١٠٢ سهم و القيمة الاسمية للسهم قدرها ٠٫٥ جنيه"
            ),
            title_ar="",
            body_ar="",
        )
    )
    assert rejected is None
    assert adri_cand is not None
    assert adri_cand["status"] == "candidate"
    assert adri_cand["action_type"] == "stock_dividend"
    assert adri_cand["extracted_effective_session"] is None
    assert adri_cand["proposed_price_factor"] == pytest.approx(35135168 / 45675719, rel=1e-5)
    assert adri_cand["reason"] == "stock_dividend_ratio_without_ex_date"

    # Stage 1 Arabic MPRC with attached ب ("زيادة باسهم مجانية")
    mprc_s1, rejected = classify_disclosure_candidate(
        _row(
            event_id="marketNews:63896",
            symbol="MPRC",
            isin="EGS78021C010",
            event_type="other",
            title="العنوان : المصريه لمدينة الانتاج الاعلامى (MPRC.CA) – تقديم مستندات زيادة راس المال (زيادة باسهم مجانية)",
            body="من 1,896,300,000جنيه مصري الى 2,250,000,000 جنيه مصري بزيادة قدرها 353,700,000 جنيه",
        )
    )
    assert rejected is None
    assert mprc_s1 is not None
    assert mprc_s1["status"] == "candidate"
    assert mprc_s1["proposed_price_factor"] == pytest.approx(1896300000 / 2250000000, rel=1e-5)

    # Stage 2 PDF-only release (no ratio in body -> unresolved)
    mprc_s2, rejected = classify_disclosure_candidate(
        _row(
            event_id="disclosureNews:298424",
            symbol="MPRC",
            isin="EGS78021C010",
            event_type="dividend",
            title="Release from Egyptian Media Production City (MPRC.CA) Regarding the Distribution of Stock Dividends",
            title_ar="بيان من المصريه لمدينة الانتاج الاعلامى (MPRC.CA)",
            body="Release from the company concerning the stock dividends. Release from the Company (239 KB)",
            body_ar="بيان من الشركة بخصوص توزيع الأسهم المجانية",
        )
    )
    assert rejected is None
    assert mprc_s2 is not None
    assert mprc_s2["status"] == "unresolved"
    assert mprc_s2["proposed_price_factor"] is None
    assert mprc_s2["reason"] == "stock_dividend_attachment_only_missing_ratio"


def test_english_and_arabic_splits_reverse_splits_and_ambiguity_guards():
    # English 2-for-1 forward split
    fwd_en, rej = classify_disclosure_candidate(
        _row(
            event_id="disclosureNews:300001",
            symbol="COMI",
            title="Commercial International Bank (COMI.CA) - Stock Split",
            body="The company announces a 2-for-1 stock split. Effective Date: 20/12/2026.",
        )
    )
    assert rej is None and fwd_en is not None
    assert fwd_en["status"] == "candidate"
    assert fwd_en["action_type"] == "stock_split"
    assert fwd_en["proposed_price_factor"] == pytest.approx(0.5)
    assert fwd_en["extracted_effective_session"] == "2026-12-20"
    assert fwd_en["reason"] == "stock_split_ratio_detected"

    # Arabic par-value forward split (10 -> 2 => factor 0.2)
    fwd_ar, rej = classify_disclosure_candidate(
        _row(
            event_id="marketNews:300002",
            symbol="HELI",
            title="تجزئة القيمة الاسمية للسهم من 10 جنيه إلى 2 جنيه (HELI.CA)",
            body="تعديل القيمة الاسمية للسهم من 10 جنيه إلى 2 جنيه اعتباراً من بداية جلسة تداول 24/12/2026",
        )
    )
    assert rej is None and fwd_ar is not None
    assert fwd_ar["status"] == "candidate"
    assert fwd_ar["action_type"] == "stock_split"
    assert fwd_ar["proposed_price_factor"] == pytest.approx(0.2)
    assert fwd_ar["extracted_effective_session"] == "2026-12-24"

    # English 1-for-5 reverse split => factor 5.0
    rev_en, rej = classify_disclosure_candidate(
        _row(
            event_id="disclosureNews:300003",
            symbol="ABUK",
            title="Abu Qir (ABUK.CA) - Reverse Stock Split",
            body="Shareholders approved a 1-for-5 reverse stock split. Ex-Split Date: 28/12/2026.",
        )
    )
    assert rej is None and rev_en is not None
    assert rev_en["status"] == "candidate"
    assert rev_en["action_type"] == "reverse_split"
    assert rev_en["proposed_price_factor"] == pytest.approx(5.0)
    assert rev_en["extracted_effective_session"] == "2026-12-28"
    assert rev_en["reason"] == "reverse_split_ratio_detected"

    # Arabic reverse split via par value consolidation (2 -> 10 => factor 5.0)
    rev_ar, rej = classify_disclosure_candidate(
        _row(
            event_id="marketNews:300004",
            symbol="ESRS",
            title="تجميع الأسهم وزيادة القيمة الاسمية (ESRS.CA)",
            body="تجميع الأسهم بواقع 1 سهم جديد لكل 5 أسهم مع زيادة القيمة الاسمية للسهم من 2 جنيه إلى 10 جنيه",
        )
    )
    assert rej is None and rev_ar is not None
    assert rev_ar["status"] == "candidate"
    assert rev_ar["action_type"] == "reverse_split"
    assert rev_ar["proposed_price_factor"] == pytest.approx(5.0)

    # Attachment-only split without ratio -> unresolved
    no_ratio, _ = classify_disclosure_candidate(
        _row(
            event_id="disclosureNews:300005",
            symbol="TMGH",
            title="Release Regarding Stock Split (TMGH.CA)",
            body="Release from the company concerning the stock split. Attachment (150 KB).",
        )
    )
    assert no_ratio is not None and no_ratio["status"] == "unresolved"
    assert no_ratio["proposed_price_factor"] is None
    assert no_ratio["reason"] == "split_missing_ratio_or_attachment_only"

    # RSC-truncated $35 body -> unresolved
    truncated, _ = classify_disclosure_candidate(
        _row(
            event_id="listingNews:300006",
            symbol="FWRY",
            title="Fawry (FWRY.CA) - Stock Split",
            body="$35",
            body_ar="$36",
        )
    )
    assert truncated is not None and truncated["status"] == "unresolved"
    assert truncated["reason"] == "truncated_disclosure_body"

    # Conflicting ratios -> unresolved
    conflict, _ = classify_disclosure_candidate(
        _row(
            event_id="disclosureNews:300007",
            symbol="ETEL",
            title="Test (ETEL.CA) Declares Stock Dividends",
            body="1 Share for each 4 Underlying Shares and 1 Share for each 2 Underlying Shares Ex-Dividend Date: 20/12/2026",
        )
    )
    assert conflict is not None and conflict["status"] == "unresolved"
    assert conflict["proposed_price_factor"] is None
    assert conflict["reason"] == "conflicting_ratio_or_ex_date"

    # Mixed cash + stock dividend without unambiguous stock ratio -> unresolved
    mixed, _ = classify_disclosure_candidate(
        _row(
            event_id="disclosureNews:300008",
            symbol="JUFO",
            event_type="dividend",
            title="Juhayna (JUFO.CA) Declares Cash Dividends and Stock Dividends",
            body="Type of Dividend : Cash EGP 0.50 and distribution of bonus shares pending EGM approval.",
        )
    )
    assert mixed is not None and mixed["status"] == "unresolved"
    assert mixed["reason"] == "ambiguous_cash_and_stock_dividend"

    # Multi-ticker ambiguous symbol (CCAP.CA - CCAPP.CA) -> unresolved
    multi_sym, _ = classify_disclosure_candidate(
        _row(
            event_id="disclosureNews:298823",
            symbol=None,
            isin="EGS73541C012",
            title="QALA For Financial Investments (CCAP.CA - CCAPP.CA) - Right Issue",
            body="Rights issue subscription price EGP 5.00; Entitled till 08/12/2026.",
            facts_json=json.dumps({"issuer_evidence": {"tickers": ["CCAP", "CCAPP"]}}),
        )
    )
    assert multi_sym is not None and multi_sym["status"] == "unresolved"
    assert multi_sym["symbol"] is None
    assert multi_sym["action_type"] == "rights_issue"
    assert multi_sym["reason"] == "rights_issue_missing_or_ambiguous_symbol"


@pytest.mark.parametrize(
    ("label", "kwargs", "expected_bucket"),
    [
        (
            "en_cash_dividend_uefm",
            dict(
                event_id="disclosureNews:299075",
                symbol="UEFM",
                event_type="dividend",
                title="Upper Egypt Flour Mills (UEFM.CA) Declares Cash Dividends",
                title_ar="مطاحن مصر العليا تعلن عن توزيع نقدي",
                body="Type of Dividend : Cash | Coupon No. : 31 | Dividend per Share : EGP 18.000 | Dividend Date : 16/12/2026",
            ),
            "cash_dividend",
        ),
        (
            "ar_cash_dividend_infi",
            dict(
                event_id="marketNews:347916",
                symbol="INFI",
                event_type="other",
                title="تعلن عن توزيع نقدي (INFI.CA)",
                body="تقرر توزيع الكوبون رقم (4) بواقع 1.000 جنيه للسهم الواحد حتى نهاية جلسة يوم الخميس 10/12/2026",
            ),
            "cash_dividend",
        ),
        (
            "esop_cash_increase_bony",
            dict(
                event_id="listingNews:299010",
                symbol="BONY",
                event_type="capital_action",
                title="Bonyan (BONY.CA) - Capital Increase",
                title_ar="بنيان - زيادة رأس المال نقدًا إثابة وتحفيز",
                body="Funded via a bank certificate dedicated to rewarding and motivating employees and executives.",
                body_ar="نظام إثابة وتحفيز العاملين والمديرين التنفيذيين",
            ),
            "cash_capital_increase",
        ),
        (
            "ma_share_swap_oras",
            dict(
                event_id="listingNews:298732",
                symbol=None,
                isin="EGS95001C011",
                event_type="capital_action",
                title="Listing of the Cash Capital Increase Shares of Orascom Construction PLC",
                body=(
                    "through a share swap at an exchange ratio of 0.4634 shares of Orascom Construction PLC "
                    "for each one (1) share of OCI N.V with nominal value of USD 1 allocated exclusively to the shareholders of OCI N.V"
                ),
                body_ar="بواقع 0.4634 سهم مقابل كل واحد سهم عبر مبادلة الأسهم",
            ),
            "cash_capital_increase",
        ),
        (
            "post_sub_cash_listing_luts",
            dict(
                event_id="listingNews:298576",
                symbol=None,
                isin="EGS07661C019",
                event_type="capital_action",
                title="Cash Capital Increase for Lotus",
                body="Paid in cash according to a bank certificate. Rights Issue of Such increase will be deleted From The EGX database.",
            ),
            "cash_capital_increase",
        ),
        (
            "use_of_proceeds_report",
            dict(
                event_id="disclosureNews:298736",
                symbol="SPHT",
                event_type="other",
                title="Disclosure form on the use of proceeds from the capital increase subscription",
                title_ar="نموذج الإفصاح عن استخدام متحصلات اكتتاب زيادة رأس المال",
                body="Quarterly report on proceeds usage.",
            ),
            "non_adjusting_corporate_notice",
        ),
        (
            "feasibility_study",
            dict(
                event_id="disclosureNews:298666",
                symbol="MPCI",
                event_type="other",
                title="Summary of financial and accounting feasibility study for a capital increase",
                title_ar="دراسة الجدوى المالية والمحاسبية لزيادة رأس المال",
                body="Feasibility study submitted.",
            ),
            "non_adjusting_corporate_notice",
        ),
        (
            "treasury_cancellation_mbsc",
            dict(
                event_id="listingNews:297417",
                symbol="MBSC",
                event_type="treasury_shares",
                title="Misr Beni Suef Cement (MBSC.CA) - Capital Decrease Through Terminating Treasury Stocks",
                title_ar="تخفيض رأس المال المصدر والمدفوع بإعدام أسهم خزينة",
                body="Cancel 2,457,327 treasury shares at par value EGP 10.00.",
            ),
            "non_adjusting_corporate_notice",
        ),
        (
            "bond_partial_redemption_par_value",
            dict(
                event_id="listingNews:299093",
                symbol=None,
                isin="EGB69611S0E9",
                event_type="other",
                title="Periodic Partial Redemption for the Listed Bonds at a par value of EGP 28.37226",
                body="Securitization bonds partial redemption.",
            ),
            "fixed_income_or_member",
        ),
        (
            "bond_coupon",
            dict(
                event_id="disclosureNews:299078",
                symbol=None,
                isin="EGB69611S0E9",
                event_type="dividend",
                title="Declares Bond Dividends for Coupon No. (27)",
                body="Coupon Amount: EGP 1.49",
            ),
            "fixed_income_or_member",
        ),
        (
            "treasury_bill_par_value",
            dict(
                event_id="listingNews:299080",
                symbol=None,
                isin="EGT998061261",
                event_type="treasury_shares",
                title="Egyptian Treasury Bills Increasing the Issue Size at a par value of EGP 25,000",
                body="Treasury Bills subscription re-open.",
            ),
            "fixed_income_or_member",
        ),
        (
            "member_news",
            dict(
                event_id="memberNews:9901",
                symbol=None,
                isin=None,
                event_type="other",
                title="Stock split margin notice for brokerage members",
                body="Brokerage operational circular.",
            ),
            "fixed_income_or_member",
        ),
        (
            "routine_par_value_mention",
            dict(
                event_id="disclosureNews:298949",
                symbol="POUL",
                event_type="other",
                title="Release from Cairo Poultry (POUL.CA) Regarding the EGM Decisions",
                body="Amended articles keeping par value at EGP 2 per share.",
            ),
            "routine_or_unrelated",
        ),
    ],
)
def test_false_positive_traps_rejected(label, kwargs, expected_bucket):
    cand, bucket = classify_disclosure_candidate(_row(**kwargs))
    assert cand is None, f"{label} unexpectedly flagged: {cand}"
    assert bucket == expected_bucket


def test_rights_issue_and_unspecified_capital_action_stay_unresolved():
    dein, rej = classify_disclosure_candidate(
        _row(
            event_id="disclosureNews:299004",
            symbol="DEIN",
            isin="EGS63021C019",
            event_type="other",
            title="Delta Insurance (DEIN.CA) - Right Issue",
            title_ar="الدلتا للتأمين - حق اكتتاب",
            body="Subscription Price : EGP 4 | Entitled to Rights Issue till : 13/12/2026",
        )
    )
    assert rej is None and dein is not None
    assert dein["status"] == "unresolved"
    assert dein["action_type"] == "rights_issue"
    assert dein["proposed_price_factor"] is None
    assert dein["reason"] == "rights_issue_requires_terp_review"

    ambig_cap, rej = classify_disclosure_candidate(
        _row(
            event_id="disclosureNews:300099",
            symbol="ALCN",
            event_type="capital_action",
            title="Alexandria Container (ALCN.CA) - Capital Increase",
            body="Board approved submitting capital increase documents to FRA.",
        )
    )
    assert rej is None and ambig_cap is not None
    assert ambig_cap["status"] == "unresolved"
    assert ambig_cap["action_type"] == "capital_action"
    assert ambig_cap["reason"] == "ambiguous_capital_action_funding_unspecified"


def test_manifest_dedup_revision_dedup_readonly_cli_and_outcome_isolation(tmp_path, monkeypatch, capsys):
    manifest_before = DEFAULT_MANIFEST.read_bytes()
    manifest_copy = tmp_path / "corporate_actions.json"
    manifest_copy.write_bytes(manifest_before)

    db_file = tmp_path / "phase7b.db"
    with sqlite3.connect(db_file) as conn:
        conn.executescript(
            STORAGE_SCHEMA
            + DISCLOSURE_SCHEMA
            + """
            CREATE TABLE scanner_signals (
                run_id INTEGER, symbol TEXT, generated_at TEXT, feature_session TEXT,
                latest_close REAL, next_day_target REAL, next_day_stop_loss REAL,
                next_day_label TEXT, swing_label TEXT, swing_target REAL, swing_stop_loss REAL
            );
            """
        )
        _insert_rows(
            conn,
            [
                # Already in manifest by event_id -> deduplicated
                _row(
                    event_id="disclosureNews:299009",
                    symbol="EASB",
                    isin="EGS681D1C010",
                    published_at="2026-12-02T10:00:00+00:00",
                    event_type="dividend",
                    title="EASB Declares a Stock Dividends",
                    body="1 Share for each 4 Underlying Shares Ex-Dividend Date: 17/12/2026",
                    source_url="https://beta.egx.com.eg/en/media-center?tab=disclosure&newsCode=299009&openNewsDetails=1",
                ),
                # Stage 2 EASB pre-notice -> superseded by verified 2026-12-17 EASB in manifest
                _row(
                    event_id="disclosureNews:298951",
                    symbol="EASB",
                    isin="EGS681D1C010",
                    published_at="2026-12-01T10:00:00+00:00",
                    event_type="dividend",
                    title="Release Concerning Stock Dividends",
                    body="Release from the Company (239 KB)",
                    source_url="https://beta.egx.com.eg/en/media-center?tab=disclosure&newsCode=298951&openNewsDetails=1",
                ),
                # Future EASB stock dividend well past 45-day window -> NOT suppressed
                _row(
                    event_id="disclosureNews:399999",
                    symbol="EASB",
                    isin="EGS681D1C010",
                    published_at="2026-12-03T10:00:00+00:00",
                    event_type="dividend",
                    title="EASB Future Stock Dividends",
                    body="1 Share for each 10 Underlying Shares Ex-Dividend Date: 15/03/2027",
                    source_url="https://beta.egx.com.eg/en/media-center?tab=disclosure&newsCode=399999&openNewsDetails=1",
                ),
                # Two revisions of same event_id (older non-ratio revision vs newer 2-for-1 split revision)
                _row(
                    event_id="disclosureNews:300500",
                    content_hash="rev_old",
                    symbol="COMI",
                    published_at="2026-12-03T09:00:00+00:00",
                    known_at="2026-12-03T09:05:00Z",
                    event_type="other",
                    title="COMI Stock Split",
                    body="Attachment only.",
                    source_url="https://beta.egx.com.eg/en/media-center?tab=disclosure&newsCode=300500",
                ),
                _row(
                    event_id="disclosureNews:300500",
                    content_hash="rev_new",
                    symbol="COMI",
                    published_at="2026-12-03T09:00:00+00:00",
                    known_at="2026-12-03T11:00:00Z",
                    event_type="other",
                    title="COMI Stock Split",
                    body="Approved 2-for-1 stock split. Effective Date: 22/12/2026.",
                    source_url="https://beta.egx.com.eg/en/media-center?tab=disclosure&newsCode=300500",
                ),
                # Unresolved MPRC Stage 2
                _row(
                    event_id="disclosureNews:298424",
                    symbol="MPRC",
                    published_at="2026-11-23T10:00:00+00:00",
                    event_type="dividend",
                    title="MPRC Stock Dividends",
                    body="Release from the Company (239 KB)",
                    source_url="https://beta.egx.com.eg/en/media-center?tab=disclosure&newsCode=298424",
                ),
                # Cash dividend trap
                _row(
                    event_id="disclosureNews:299075",
                    symbol="UEFM",
                    event_type="dividend",
                    title="UEFM Declares Cash Dividends",
                    body="Type of Dividend : Cash EGP 18.000",
                    source_url="https://beta.egx.com.eg/en/media-center?tab=disclosure&newsCode=299075",
                ),
            ],
        )
        conn.commit()

        scan = scan_disclosure_candidates(conn, manifest_path=manifest_copy)
        assert scan["read_only"] is True
        assert scan["auto_applied"] is False
        assert scan["scanned_disclosures"] == 6
        assert scan["already_in_manifest_count"] == 2
        assert scan["candidate_count"] == 2
        assert scan["unresolved_count"] == 1
        assert scan["pending_count"] == 3
        assert [c["event_id"] for c in scan["candidates"]] == [
            "disclosureNews:399999",
            "disclosureNews:300500",
            "disclosureNews:298424",
        ]
        # Latest revision of 300500 won
        comi = next(c for c in scan["candidates"] if c["event_id"] == "disclosureNews:300500")
        assert comi["status"] == "candidate"
        assert comi["proposed_price_factor"] == pytest.approx(0.5)

        # include_recorded=True surfaces deduplicated manifest entries with match reasons
        full_scan = scan_disclosure_candidates(conn, manifest_path=manifest_copy, include_recorded=True)
        by_id = {c["event_id"]: c for c in full_scan["candidates"]}
        assert by_id["disclosureNews:299009"]["manifest_match_reason"] == "event_id"
        assert by_id["disclosureNews:298951"]["manifest_match_reason"] == "superseded_verified_action"

        # Unverified candidates never alter corporate_actions or verified_outcomes
        assert conn.execute("SELECT COUNT(*) FROM corporate_actions").fetchone()[0] == 0

    # Verify unverified candidate does NOT alter price adjustment in verified_history
    monkeypatch.setattr(verified_history, "completed_session", lambda: date(2026, 12, 24))
    with sqlite3.connect(db_file) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute(
            "INSERT INTO scanner_signals VALUES (1, 'COMI', '2026-12-21T18:00:00Z', '2026-12-21', 100.0, 105.0, 95.0, 'cand', 'swing', 120.0, 90.0)"
        )
        conn.execute(
            "INSERT INTO source_prices (ticker, trade_date, source, open, high, low, close, volume, confidence, collected_at) VALUES "
            "('COMI', '2026-12-22', 'tradingview', 50.0, 53.0, 49.5, 52.0, 10000, 0.85, '2026-12-22T18:00:00Z')"
        )
        verified_history.resolve_history(conn, "2026-12-22")
        row = conn.execute("SELECT next_day_hit, next_day_status FROM verified_outcomes WHERE symbol='COMI'").fetchone()
        assert (row["next_day_hit"], row["next_day_status"]) == (None, "corporate_action_review")

    # Verify CLI scan-disclosures (text & --json) and strictly read-only enforcement
    assert manage_corporate_actions.main(["scan-disclosures", "--db", str(db_file), "--manifest", str(manifest_copy)]) == 0
    text_out = capsys.readouterr().out
    assert "disclosureNews:300500" in text_out
    assert "COMI" in text_out
    assert "unverified candidates are never auto-applied" in text_out

    assert manage_corporate_actions.main(["scan-disclosures", "--db", str(db_file), "--manifest", str(manifest_copy), "--json"]) == 0
    json_out = json.loads(capsys.readouterr().out)
    assert json_out["pending_count"] == 3
    assert json_out["auto_applied"] is False

    with pytest.raises(SystemExit):
        manage_corporate_actions.main(["scan-disclosures", "--db", str(db_file), "--sync"])

    # Manifest and repo corporate_actions.json remain completely untouched
    assert manifest_copy.read_bytes() == manifest_before
    assert DEFAULT_MANIFEST.read_bytes() == manifest_before


def test_weekly_review_surfaces_candidates_safely_and_stays_under_telegram_limit(tmp_path):
    manifest_copy = tmp_path / "corporate_actions.json"
    manifest_copy.write_bytes(DEFAULT_MANIFEST.read_bytes())

    # 1. Minimal DB without disclosure_events table
    with weekly_connection() as conn:
        audit_data(conn, NOW, [])
        report = build_weekly(conn, weekly_frame(), date(2026, 11, 12), NOW, manifest_path=manifest_copy)
        assert report["corporate_action_candidates"]["table_present"] is False
        text = format_weekly(report)
        assert "disclosure archive unavailable" in text
        assert len(text) < 4096

    # 2. DB with >5 pending candidates + 0 pending state
    with weekly_connection() as conn:
        conn.executescript(DISCLOSURE_SCHEMA)
        audit_data(conn, NOW, [])
        frame = weekly_frame()

        empty_report = build_weekly(conn, frame, date(2026, 11, 12), NOW, manifest_path=manifest_copy)
        assert empty_report["corporate_action_candidates"]["pending_count"] == 0
        empty_text = format_weekly(empty_report)
        assert "0 pending" in empty_text
        assert len(empty_text) < 4096

        rows = [
            _row(
                event_id=f"disclosureNews:{310000 + i}",
                symbol=f"SYM{i}",
                published_at=f"2026-12-0{min(i + 1, 9)}T10:00:00+00:00",
                event_type="other",
                title=f"SYM{i} Stock Split",
                body=f"Approved 2-for-1 stock split. Effective Date: 2{i}/12/2026.",
                source_url=f"https://beta.egx.com.eg/en/media-center?tab=disclosure&newsCode={310000 + i}",
            )
            for i in range(7)
        ]
        _insert_rows(conn, rows)
        report = build_weekly(conn, frame, date(2026, 11, 12), NOW, manifest_path=manifest_copy)
        ca = report["corporate_action_candidates"]
        assert ca["pending_count"] == 7
        assert ca["candidate_count"] == 7
        assert ca["auto_applied"] is False
        json.dumps(report, allow_nan=False)

        text = format_weekly(report)
        assert "Corporate action candidates (unverified, review-only; never auto-applied): 7 candidate, 0 unresolved (7 pending):" in text
        assert "+2 more (run: python tools/manage_corporate_actions.py scan-disclosures)" in text
        assert len(text) < 4096

        # Legacy frozen report compatibility when corporate_action_candidates is absent
        legacy = dict(report)
        legacy.pop("corporate_action_candidates")
        legacy_text = format_weekly(legacy)
        assert "Corporate action candidates" not in legacy_text
