import re
from .normalization import normalize, sentences

def matched_phrases(text,phrases):
    haystack=' '+normalize(text)+' '
    found=[]
    for phrase in phrases:
        needle=' '+normalize(phrase)+' '
        if needle.strip() and needle in haystack:found.append(phrase)
    return found

def opportunity_evidence(text,category_terms,intent_registry,negative_terms):
    found=[];all_intents=[]
    for key,phrases in intent_registry.items():
        hits=matched_phrases(text,phrases)
        if hits:all_intents.extend(hits)
    for sentence in sentences(text):
        categories=matched_phrases(sentence,category_terms)
        intents=matched_phrases(sentence,[p for values in intent_registry.values() for p in values])
        if categories or intents:
            found.append({'text':sentence,'category_terms':categories,'intent_terms':intents,'rule_ids':['R-CATEGORY-CONTEXT' if categories else '', 'R-INTENT-CALL' if any(x in intents for x in intent_registry.get('call',[])) else 'R-INTENT-APPLY' if intents else '']})
    negative=matched_phrases(text,negative_terms)
    return {'intent_hits':all_intents,'sentences':found,'negative_hits':negative}

def clean_rule_ids(values):return list(dict.fromkeys(v for v in values if v))
