import re
from datetime import date, datetime

MONTH=r'(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)'
DATE_PATTERN=re.compile(rf'\b(?:\d{{4}}-\d{{1,2}}-\d{{1,2}}|\d{{1,2}}[/-]\d{{1,2}}[/-]\d{{2,4}}|{MONTH}\s+\d{{1,2}},?\s+\d{{4}}|\d{{1,2}}\s+{MONTH}\s+\d{{4}})\b',re.I)
DEADLINE_CUE=re.compile(r'(?i)\b(deadline|last date|closing date|applications? close|apply before|submit by|submission deadline|due date|extended to|closes on)\b')
START_CUE=re.compile(r'(?i)\b(application(?:s)? open(?:s)?|call opens|opens on|opening date|applications? begin)\b')
FORMATS=('%Y-%m-%d','%d/%m/%Y','%d-%m-%Y','%d/%m/%y','%d-%m-%y','%B %d, %Y','%b %d, %Y','%B %d %Y','%b %d %Y','%d %B %Y','%d %b %Y')

def parse_date(value):
    value=' '.join(value.replace(',',' ').split())
    candidates=[value,value.replace(' ',' , ',1)]
    for candidate in candidates:
        for fmt in FORMATS:
            try:return datetime.strptime(candidate,fmt).date().isoformat()
            except ValueError:pass
    return None

def extract_dates(text):
    deadlines=[];starts=[]
    for sentence in re.split(r'(?<=[.!?])\s+|\n+',text or ''):
        cue=DEADLINE_CUE.search(sentence)
        start_cue=START_CUE.search(sentence)
        for match in DATE_PATTERN.finditer(sentence):
            item={'original':match.group(0),'normalized':parse_date(match.group(0)),'evidence':sentence.strip()}
            if cue and (not start_cue or cue.start()<start_cue.start()):deadlines.append(item)
            elif start_cue:starts.append(item)
    return {'deadlines':_unique(deadlines),'starts':_unique(starts)}

def _unique(items):
    seen=set();out=[]
    for item in items:
        key=(item['original'].casefold(),item['evidence'])
        if key not in seen:seen.add(key);out.append(item)
    return out
