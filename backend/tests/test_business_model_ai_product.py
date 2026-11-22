"""Founders who sell an AI product straight to ordinary people are not operators.

Found on a real founder: an AI career-guidance app for students was treated as
a coaching institute and asked "would classes still run?" and "if you stopped
teaching, how much income would go?". The trade test only recognised a founder
whose CUSTOMER is a business of the trade, and this founder sells to students.
"""
from types import SimpleNamespace

import pytest

from app.api.v1.diagnosis.business_model_scope import sells_tooling_into_industry


def _f(description=None, problem=None):
    return SimpleNamespace(founder_id=1, product_description=description,
                           problem_statement=problem)


AI_PRODUCTS = [
    "AI-driven career recommendations, skill-gap analysis and personalised "
    "learning roadmaps for students.",
    "An AI tutor that helps school students practise maths.",
    "AI-powered symptom checker for patients at home.",
    "A chatbot that answers tenants' questions about their lease.",
    "Career Compass AI gives every student a personalised career roadmap.",
]


@pytest.mark.parametrize("description", AI_PRODUCTS)
def test_an_ai_product_is_recognised(description):
    assert sells_tooling_into_industry(_f(description)) is True


def test_the_real_founder_is_recognised_from_the_problem_statement():
    """The description said little; the product was named in the problem."""
    founder = _f(
        "Career guidance for students.",
        "Students often struggle to choose the right career path due to a lack "
        "of personalized guidance. Career Compass AI addresses this gap by "
        "providing AI-driven career recommendations, skill-gap analysis, "
        "personalized learning roadmaps, and interview preparation.",
    )
    assert sells_tooling_into_industry(founder) is True


STILL_OPERATORS = [
    # The same subject without a product: a counselling service, not an app.
    ("Nothing built yet. Stream and career guidance for parents of 9th-10th "
     "standard students.", None),
    # Uses AI; does not sell it.
    ("We use AI to grade our students' mock tests.", None),
    ("A coaching institute in Pune with AI-powered mock tests.", None),
    ("Physiotherapy clinic using AI-based posture analysis.", None),
    ("We run two cafes and use a chatbot for orders.", None),
    # An operator's problem statement mentioning AI must not flip them.
    ("A 40-room hotel in Goa.", "Guests expect AI-powered concierge chat now."),
    (None, "We run a coaching centre and want an AI-powered timetable."),
]


@pytest.mark.parametrize("description,problem", STILL_OPERATORS)
def test_an_operator_who_mentions_ai_is_still_an_operator(description, problem):
    assert sells_tooling_into_industry(_f(description, problem)) is False


def test_a_supplier_is_not_undone_by_a_problem_statement_about_its_customer():
    """Problem statements open with the customer. That must not read as SELF."""
    founder = _f("Appointment booking and reminders for small clinics",
                 "Clinics lose a third of their appointments to no-shows.")
    assert sells_tooling_into_industry(founder) is True
