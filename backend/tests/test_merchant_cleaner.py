import time

import pytest

from app.ingestion.merchant_cleaner import MAX_KEY_LENGTH, descriptor_key, key_similarity


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("PAYU*SWIGGY BANGALORE IN", "SWIGGY"),
        ("AMZN MKTP IN*AB12C3", "AMZN MKTP"),
        ("BUNDL TECHNOLOGIES PRIVATE LIMITED", "BUNDL TECHNOLOGIES"),
        ("UPI/123456789012/ZOMATO LTD/9988776655", "ZOMATO"),
        ("RAZ*BLINKIT 4421", "BLINKIT"),
        ("RZP*ZEPTO MUMBAI", "ZEPTO"),
        ("CCAVENUE*BOOKMYSHOW", "BOOKMYSHOW"),
        ("PAYTM*MERCHANT NAME", "MERCHANT NAME"),
        ("PAYTM MALL", "PAYTM MALL"),
        ("SWIGGY NEW DELHI", "SWIGGY"),
        ("DOMINO'S PIZZA", "DOMINOS PIZZA"),
        ("CULT.FIT", "CULT FIT"),
        ("APPLE.COM/BILL", "APPLE COM BILL"),
        ("TATA 1MG HEALTHCARE", "TATA 1MG HEALTHCARE"),
        ("ABC PVT LTD", "ABC"),
        ("UPI-SWIGGY-9876543210", "SWIGGY"),
        ("UBER INDIA SYSTEMS", "UBER SYSTEMS"),
        ("ECOM IMPS NEFT NACH AUTOPAY", ""),
        ("", ""),
        ("   ", ""),
        ("*", ""),
        ("UPI/POS/IMPS", ""),
    ],
)
def test_descriptor_key_strips_processor_and_noise_tokens(text, expected):
    assert descriptor_key(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "PAYU*SWIGGY BANGALORE IN",
        "DOMINO'S PIZZA",
        "UPI/123456789012/ZOMATO LTD/x",
        "CULT.FIT",
        "NEW DELHI X",
    ],
)
def test_descriptor_key_is_idempotent(text):
    once = descriptor_key(text)
    assert descriptor_key(once) == once


def test_descriptor_key_is_deterministic():
    text = "AMZN MKTP IN*AB12C3"
    assert descriptor_key(text) == descriptor_key(text)


def test_long_descriptor_is_bounded_at_a_token_boundary():
    text = " ".join(["WORD"] * 100)
    key = descriptor_key(text)
    assert len(key) <= MAX_KEY_LENGTH
    assert key == " ".join(["WORD"] * (MAX_KEY_LENGTH // 5))


def test_huge_input_is_handled_quickly():
    start = time.perf_counter()
    key = descriptor_key("A*" * 500_000)
    assert len(key) <= MAX_KEY_LENGTH
    assert time.perf_counter() - start < 1


def test_similarity_is_one_for_identical_keys_and_low_for_unrelated():
    assert key_similarity("SWIGGY", "SWIGGY") == 1.0
    assert key_similarity("SWIGGY", "NETFLIX") < 0.5
