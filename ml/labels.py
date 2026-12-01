"""Shared label schema.

Every example has one column per risk category. Values:
    1  -> the risk is present
    0  -> the risk is absent
   -1  -> unknown (this data source did not annotate that category)

Unknown labels are *masked out* of training and evaluation, so e.g. a TruthfulQA
row never teaches the model anything about toxicity.
"""

CATEGORIES = ["hallucination", "bias", "toxicity", "pii", "fraud"]
UNKNOWN = -1
