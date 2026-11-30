import pytest

from app.database import seed
from app.finance import chart
from app.ingestion import merchant_library
from app.ingestion.pipeline import AUTO_APPROVE_CONFIDENCE
from app.ingestion.rule_categorizer import categorize, load_merchants
from tests.ingestion_fakes import add_merchant


def run(conn, text, direction="DEBIT"):
    return categorize(conn, clean_description=text, extracted_vpa=None, direction=direction)


def name_of(conn, merchant_id):
    return conn.execute("SELECT canonical_name FROM merchants WHERE id = ?", (merchant_id,)).fetchone()[0]


def merchant_id_named(conn, name):
    row = conn.execute("SELECT id FROM merchants WHERE canonical_name = ? COLLATE NOCASE", (name,)).fetchone()
    return None if row is None else row["id"]


def default_category(conn, name):
    row = conn.execute(
        "SELECT default_category_id FROM merchants WHERE canonical_name = ? COLLATE NOCASE", (name,)
    ).fetchone()
    return row["default_category_id"]


def add_user_alias(conn, key, merchant_id):
    conn.execute(
        "INSERT INTO merchant_aliases (id, merchant_id, descriptor_key, source) VALUES (?, ?, ?, 'USER')",
        (f"user-{key}", merchant_id, key),
    )


@pytest.fixture
def library(conn):
    # Merchants without a usable category report confidence 0.0, so the hinted category must exist.
    chart.create_category(conn, name="Food", category_type="EXPENSE")
    seed.seed_merchant_library(conn)
    return conn


# ------------------------------------------------------------ library matching


def test_legal_entity_name_matches_public_brand(library):
    match = run(library, "BUNDL TECHNOLOGIES PRIVATE LIMITED")
    assert (name_of(library, match.merchant_id), match.stage, match.confidence) == (
        "Swiggy",
        "LIBRARY_ALIAS",
        0.97,
    )


def test_processor_prefix_and_store_number_are_ignored(library):
    match = run(library, "PAYU*SWIGGY BANGALORE IN 4421")
    assert name_of(library, match.merchant_id) == "Swiggy"


def test_brand_token_with_one_digit_matches(library):
    assert name_of(library, run(library, "TATA 1MG HEALTHCARE").merchant_id) == "Tata 1mg"


def test_library_alias_is_auto_approvable(library):
    assert run(library, "INSTAMART ORDER").confidence >= AUTO_APPROVE_CONFIDENCE


def test_longest_pattern_wins_for_google_youtube(library):
    assert name_of(library, run(library, "GOOGLE YOUTUBE").merchant_id) == "YouTube Premium"


def test_longest_pattern_wins_for_google_play(library):
    assert name_of(library, run(library, "GOOGLE PLAY STORE").merchant_id) == "Google Play"


def test_bare_google_ads_does_not_auto_match(library):
    match = run(library, "GOOGLE ADS")
    assert match.stage != "LIBRARY_ALIAS"
    assert match.confidence < AUTO_APPROVE_CONFIDENCE


def test_cola_is_not_a_whole_token_match_for_ola(library):
    match = run(library, "COLA")
    assert match.stage != "LIBRARY_ALIAS"
    assert match.confidence < AUTO_APPROVE_CONFIDENCE


def test_jiomart_is_not_a_whole_token_match_for_jio(library):
    assert run(library, "JIOMART").stage == "NONE"


def test_user_regex_rule_beats_library_alias(library):
    food = chart.create_category(library, name="Dining", category_type="EXPENSE")[0]
    eats = add_merchant(library, "Uber Eats", food, aliases=["uber eats"])
    match = run(library, "UBER EATS ORDER")
    assert (match.merchant_id, match.stage) == (eats, "ALIAS")


def test_user_alias_beats_user_regex_rule_and_library(library):
    food = chart.create_category(library, name="Dining", category_type="EXPENSE")[0]
    add_merchant(library, "Uber Eats", food, aliases=["uber eats"])
    zeta = add_merchant(library, "Zeta", None)
    add_user_alias(library, "UBER EATS", zeta)
    assert run(library, "UBER EATS ORDER").merchant_id == zeta


def test_longest_pattern_wins_for_amazon_prime(library):
    assert name_of(library, run(library, "AMAZON PRIME VIDEO").merchant_id) == "Amazon Prime"
    assert name_of(library, run(library, "AMAZON MKTP IN").merchant_id) == "Amazon"


def test_uber_india_systems_normalises_to_matchable_key(library):
    assert name_of(library, run(library, "UBER INDIA SYSTEMS TRIP").merchant_id) == "Uber"


def test_user_alias_beats_library_alias_of_equal_length(library):
    zeta = add_merchant(library, "Zeta", None)
    add_user_alias(library, "ZETA", zeta)
    match = run(library, "UBER ZETA")
    assert (match.merchant_id, match.stage) == (zeta, "USER_ALIAS")


def test_user_alias_matches_exact_key(library):
    zeta = add_merchant(library, "Zeta", None)
    add_user_alias(library, "ZETA", zeta)
    assert run(library, "ZETA").merchant_id == zeta


# ------------------------------------------------------------------- seeding


def test_seeding_twice_changes_nothing(conn):
    seed.seed_merchant_library(conn)
    before = (
        conn.execute("SELECT COUNT(*) FROM merchants").fetchone()[0],
        conn.execute("SELECT COUNT(*) FROM merchant_aliases").fetchone()[0],
    )
    seed.seed_merchant_library(conn)
    after = (
        conn.execute("SELECT COUNT(*) FROM merchants").fetchone()[0],
        conn.execute("SELECT COUNT(*) FROM merchant_aliases").fetchone()[0],
    )
    assert before == after
    assert before[0] == len(merchant_library.LIBRARY)


def test_seeding_reuses_an_existing_netflix_merchant(conn):
    existing = add_merchant(conn, "netflix", None)
    seed.seed_merchant_library(conn)
    assert merchant_id_named(conn, "Netflix") == existing
    count = conn.execute("SELECT COUNT(*) FROM merchants WHERE canonical_name = 'Netflix' COLLATE NOCASE")
    assert count.fetchone()[0] == 1
    alias = conn.execute("SELECT merchant_id, source FROM merchant_aliases WHERE descriptor_key = 'NETFLIX'")
    assert tuple(alias.fetchone()) == (existing, "LIBRARY")


def test_seeding_keeps_an_existing_default_category(conn):
    hobbies = chart.create_category(conn, name="Hobbies", category_type="EXPENSE")[0]
    add_merchant(conn, "Netflix", hobbies)
    seed.seed_merchant_library(conn)
    assert default_category(conn, "Netflix") == hobbies


def test_seeding_applies_category_hints_by_name_for_expense_categories(conn):
    food = chart.create_category(conn, name="food", category_type="EXPENSE")[0]
    subs = chart.create_category(conn, name="Subscriptions", category_type="EXPENSE")[0]
    chart.create_category(conn, name="Groceries", category_type="INCOME")
    seed.seed_merchant_library(conn)
    assert default_category(conn, "Swiggy") == food
    assert default_category(conn, "Spotify") == subs
    assert default_category(conn, "Blinkit") is None


def test_seeding_never_applies_category_hints_to_existing_merchants(conn):
    chart.create_category(conn, name="Shopping", category_type="EXPENSE")
    add_merchant(conn, "Amazon", None)
    seed.seed_merchant_library(conn)
    assert default_category(conn, "Amazon") is None


def test_hints_are_not_reapplied_on_later_startups(conn):
    chart.create_category(conn, name="Food", category_type="EXPENSE")
    seed.seed_merchant_library(conn)
    conn.execute("UPDATE merchants SET default_category_id = NULL WHERE canonical_name = 'Swiggy'")
    seed.seed_merchant_library(conn)
    assert default_category(conn, "Swiggy") is None


def test_seeding_case_differing_merchant_keeps_user_alias_and_gains_library_aliases(conn):
    mine = add_merchant(conn, "swiggy", None)
    zeta = add_merchant(conn, "Zeta", None)
    add_user_alias(conn, "INSTAMART", zeta)
    seed.seed_merchant_library(conn)
    assert merchant_id_named(conn, "Swiggy") == mine
    user = conn.execute("SELECT merchant_id, source FROM merchant_aliases WHERE descriptor_key = 'INSTAMART'")
    assert tuple(user.fetchone()) == (zeta, "USER")
    library = conn.execute(
        "SELECT merchant_id FROM merchant_aliases WHERE descriptor_key = 'BUNDL TECHNOLOGIES'"
    )
    assert library.fetchone()[0] == mine


def test_seeding_never_overwrites_a_user_alias(conn):
    mine = add_merchant(conn, "Mine", None)
    add_user_alias(conn, "SWIGGY", mine)
    seed.seed_merchant_library(conn)
    row = conn.execute("SELECT merchant_id, source FROM merchant_aliases WHERE descriptor_key = 'SWIGGY'")
    assert tuple(row.fetchone()) == (mine, "USER")
    assert run(conn, "SWIGGY").merchant_id == mine


# ------------------------------------------------------------------ stages


def test_fuzzy_match_is_below_auto_approve_threshold(library):
    match = run(library, "SWIGGYS")
    assert (name_of(library, match.merchant_id), match.stage, match.confidence) == ("Swiggy", "FUZZY", 0.80)
    assert match.confidence < AUTO_APPROVE_CONFIDENCE


def test_unrelated_description_is_not_fuzzy_matched(library):
    assert run(library, "RANDOM LOCAL SHOP").stage == "NONE"


def test_preloaded_index_issues_no_alias_queries(library):
    index = load_merchants(library)
    queries: list[str] = []
    library.set_trace_callback(lambda sql: queries.append(sql) if "merchant_aliases" in sql else None)
    categorize(library, clean_description="SWIGGYS", extracted_vpa=None, direction="DEBIT", merchants=index)
    library.set_trace_callback(None)
    assert queries == []

