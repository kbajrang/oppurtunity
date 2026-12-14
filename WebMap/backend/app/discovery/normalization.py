import re
import unicodedata

def normalize(text):
    text=unicodedata.normalize('NFKC',text or '').casefold().replace('&',' and ')
    text=re.sub(r"[^\w]+",' ',text,flags=re.UNICODE)
    return re.sub(r'\s+',' ',text).strip()

def sentences(text):
    return [part.strip() for part in re.split(r'(?<=[.!?])\s+|\n+',text or '') if part.strip()]

def tokens(text):return set(normalize(text).split())
