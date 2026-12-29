import re
from .normalization import sentences

PATTERN=re.compile(r'(?i)\b(eligibility|eligible|who can apply|applicants? must|applicants? should|beneficiaries|open to|available to|target group|targeted at|for (?:students?|farmers?|researchers?|ngos?|nonprofits?|women|tribal communities))\b')

def extract_eligibility(text):
    found=[s for s in sentences(text) if PATTERN.search(s)]
    return list(dict.fromkeys(found))
