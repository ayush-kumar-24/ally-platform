"""The low-confidence opener must not blame the founder for answering too little.

LOW_CONFIDENCE is selected on the confidence score, not on the number of
answers. A real founder who answered all 30 questions was told "you did not
answer enough questions this time" -- untrue, and the first line of their report.
"""
from app.api.v1.reports.narrator import TemplateNarrator


def test_hedge_does_not_claim_too_few_answers():
    prose = TemplateNarrator()._hedge(None, None)
    assert "did not answer enough" not in prose
    assert "enough questions" not in prose
    assert prose.startswith("We're not fully sure about this read yet.")
    assert "first read to check, not a final answer" in prose
