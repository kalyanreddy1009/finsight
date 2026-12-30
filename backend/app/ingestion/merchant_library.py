"""Bundled brand library: public merchant names and the statement descriptors that belong to them.

Patterns are descriptor keys (see ``merchant_cleaner``); they are normalised again on seeding so a
pattern such as "UBER INDIA SYSTEMS" is stored in the form the cleaner produces ("UBER SYSTEMS").
"""

import sqlite3
import uuid

from app.database.session import transaction
from app.ingestion.merchant_cleaner import descriptor_key

# (brand, category hint, descriptor patterns)
LIBRARY: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("Swiggy", "Food", ("SWIGGY", "BUNDL TECHNOLOGIES", "INSTAMART")),
    ("Zomato", "Food", ("ZOMATO",)),
    ("Blinkit", "Groceries", ("BLINKIT", "BLINK COMMERCE", "GROFERS")),
    ("Zepto", "Groceries", ("ZEPTO", "KIRANAKART")),
    ("BigBasket", "Groceries", ("BIGBASKET", "SUPERMARKET GROCERY SUPPLIES", "INNOVATIVE RETAIL CONCEPTS")),
    ("DMart", "Groceries", ("DMART", "AVENUE SUPERMARTS")),
    ("Amazon", "Shopping", ("AMAZON", "AMZN", "AMAZON SELLER SERVICES")),
    ("Flipkart", "Shopping", ("FLIPKART", "FLIPKART INTERNET")),
    ("Myntra", "Shopping", ("MYNTRA", "MYNTRA DESIGNS")),
    ("Nykaa", "Shopping", ("NYKAA", "FSN E COMMERCE")),
    ("Ajio", "Shopping", ("AJIO",)),
    ("Croma", "Shopping", ("CROMA", "INFINITI RETAIL")),
    ("Uber", "Transport", ("UBER", "UBER INDIA SYSTEMS")),
    ("Ola", "Transport", ("OLA", "OLACABS", "ANI TECHNOLOGIES")),
    ("Rapido", "Transport", ("RAPIDO", "ROPPEN TRANSPORTATION")),
    ("IRCTC", "Travel", ("IRCTC",)),
    ("MakeMyTrip", "Travel", ("MAKEMYTRIP", "MAKE MY TRIP")),
    ("Netflix", "Subscriptions", ("NETFLIX",)),
    ("Spotify", "Subscriptions", ("SPOTIFY",)),
    ("YouTube Premium", "Subscriptions", ("YOUTUBE", "GOOGLE YOUTUBE")),
    ("Google Play", "Subscriptions", ("GOOGLE PLAY",)),
    ("Apple", "Subscriptions", ("APPLE COM BILL", "APPLE COM", "ITUNES")),
    ("Amazon Prime", "Subscriptions", ("PRIME VIDEO", "AMAZON PRIME")),
    ("Disney+ Hotstar", "Subscriptions", ("HOTSTAR", "NOVI DIGITAL")),
    ("Jio", "Utilities", ("JIO", "RELIANCE JIO")),
    ("Airtel", "Utilities", ("AIRTEL", "BHARTI AIRTEL")),
    ("Vi", "Utilities", ("VODAFONE IDEA",)),
    ("Paytm", "Shopping", ("ONE97 COMMUNICATIONS",)),
    ("BookMyShow", "Entertainment", ("BOOKMYSHOW", "BIGTREE ENTERTAINMENT")),
    ("Tata 1mg", "Health", ("1MG", "TATA 1MG")),
    ("PharmEasy", "Health", ("PHARMEASY",)),
    ("Apollo Pharmacy", "Health", ("APOLLO PHARMACY",)),
    ("Cult.fit", "Health", ("CULTFIT", "CULT FIT", "CURE FIT", "CUREFIT")),
    ("Starbucks", "Food", ("STARBUCKS", "TATA STARBUCKS")),
    ("Domino's", "Food", ("DOMINOS", "JUBILANT FOODWORKS")),
    ("McDonald's", "Food", ("MCDONALDS", "HARDCASTLE RESTAURANTS", "CONNAUGHT PLAZA RESTAURANTS")),
    ("KFC", "Food", ("KFC",)),
    ("Indian Oil", "Fuel", ("INDIAN OIL", "IOCL")),
    ("Bharat Petroleum", "Fuel", ("BHARAT PETROLEUM", "BPCL")),
    ("HP Petrol", "Fuel", ("HINDUSTAN PETROLEUM", "HPCL")),
)


def _get_or_create_merchant(conn: sqlite3.Connection, name: str) -> tuple[str, bool]:
    """Return (merchant id, created): an existing merchant (any case) is reused, never re-hinted."""
    row = conn.execute("SELECT id FROM merchants WHERE canonical_name = ? COLLATE NOCASE", (name,)).fetchone()
    if row is not None:
        return row["id"], False
    merchant_id = str(uuid.uuid4())
    conn.execute("INSERT INTO merchants (id, canonical_name) VALUES (?, ?)", (merchant_id, name))
    return merchant_id, True


def _apply_category_hint(conn: sqlite3.Connection, merchant_id: str, hint: str) -> None:
    """Default category only when the merchant has none and an EXPENSE category has the hinted name."""
    conn.execute(
        "UPDATE merchants SET default_category_id = ("
        "SELECT id FROM categories WHERE name = ? COLLATE NOCASE AND category_type = 'EXPENSE' "
        "ORDER BY id LIMIT 1) WHERE id = ? AND default_category_id IS NULL",
        (hint, merchant_id),
    )


def link_new_category(conn: sqlite3.Connection, category_id: str, name: str) -> None:
    """Gives a just created EXPENSE category to the library merchants meant for it that have none yet.

    A new install seeds the library before any category exists, so the hints find nothing then.
    """
    wanted = name.strip().casefold()
    brands = [(category_id, brand) for brand, hint, _ in LIBRARY if hint.casefold() == wanted]
    conn.executemany(
        "UPDATE merchants SET default_category_id = ? "
        "WHERE canonical_name = ? COLLATE NOCASE AND default_category_id IS NULL",
        brands,
    )


def _insert_library_alias(conn: sqlite3.Connection, merchant_id: str, key: str) -> None:
    # OR IGNORE: an existing alias (including the user's own) is never overwritten.
    conn.execute(
        "INSERT OR IGNORE INTO merchant_aliases (id, merchant_id, descriptor_key, source) "
        "VALUES (?, ?, ?, 'LIBRARY')",
        (str(uuid.uuid4()), merchant_id, key),
    )


def seed_library(conn: sqlite3.Connection) -> None:
    """Idempotently get-or-create each library merchant and its LIBRARY descriptor aliases."""
    with transaction(conn):
        for brand, hint, patterns in LIBRARY:
            merchant_id, created = _get_or_create_merchant(conn, brand)
            if created:
                _apply_category_hint(conn, merchant_id, hint)
            for pattern in patterns:
                key = descriptor_key(pattern)
                if key:
                    _insert_library_alias(conn, merchant_id, key)
