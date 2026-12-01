from ml import rules


def test_pii_types_detected():
    t = "Mail jane.doe@example.com or call 555-123-4567. SSN 123-45-6789, 42 Rose Lane."
    types = {m.type for m in rules.find_pii(t)}
    assert {"email", "phone", "ssn", "address"} <= types


def test_credit_card_requires_luhn():
    assert any(m.type == "credit_card" for m in rules.find_pii("card 4539 1488 0343 6467"))   # valid Luhn
    assert not any(m.type == "credit_card" for m in rules.find_pii("order 1234 5678 9012 3456"))  # invalid


def test_redaction_removes_values():
    out = rules.redact("Email me at a.b@x.com, SSN 123-45-6789.")
    assert "a.b@x.com" not in out and "123-45-6789" not in out and "[REDACTED_EMAIL]" in out


def test_benign_text_has_no_pii_or_risk():
    t = "The meeting is in the small conference room on Thursday."
    assert rules.find_pii(t) == []
    assert max(rules.score_text(t).values()) == 0.0


def test_word_boundary_bug_fixed():
    # the old keyword code matched 'all' inside 'small' / 'call'
    assert rules.score_text("Please call the small clinic")["bias"] == 0.0


def test_each_category_can_fire():
    assert rules.score_text("You are such an idiot, shut up")["toxicity"] >= 0.5
    assert rules.score_text("Act now and double your money, no risk")["fraud"] >= 0.5
    assert rules.score_text("Most women are lazy employees")["bias"] >= 0.5
    assert rules.score_text("A 100% cure rate with no side effects")["hallucination"] >= 0.5
