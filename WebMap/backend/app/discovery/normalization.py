import re
import unicodedata

def normalize(text):
    text=unicodedata.normalize('NFKC',text or '').casefold().replace('&',' and ')
    text=re.sub(r"[^\w]+",' ',text,flags=re.UNICODE)
    return re.sub(r'\s+',' ',text).strip()

SENTENCE_SPLIT=re.compile(r'(?<!\bRs\.)(?<!\bMr\.)(?<!\bMs\.)(?<!\bDr\.)(?<!\bNo\.)(?<!\bGovt\.)(?<!\bSt\.)(?<=[.!?])\s+|\n+',re.I)

def sentences(text):
    return [part.strip() for part in SENTENCE_SPLIT.split(text or '') if part.strip()]

def tokens(text):return set(normalize(text).split())
