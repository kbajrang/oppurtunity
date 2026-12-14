import re
from .normalization import sentences

APPLICATION=re.compile(r'(?i)\b(apply|application|submit|submission|proposal|register|nominate|send your|upload|required documents|application process|application form)\b')
REQUIRED=re.compile(r'(?i)\b(required documents|documents required|attach|supporting documents|must include|submit the following)\b')
EMAIL=re.compile(r'(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b')
PHONE=re.compile(r'(?<!\w)(?:\+?\d[\d .()/-]{7,}\d)(?!\w)')
URL=re.compile(r'https?://[^\s<>\"\']+',re.I)

def extract_application(text,links=None):
    items=[s for s in sentences(text) if APPLICATION.search(s)]
    required=[s for s in sentences(text) if REQUIRED.search(s)]
    urls=[]
    for link in links or []:
        target=link.get('url') or link.get('uri')
        label=link.get('text') or link.get('label') or ''
        if target and re.search(r'(?i)apply|application|register|submit|proposal|nomination|tender|portal',label+' '+target):urls.append(target)
    urls.extend(URL.findall(' '.join(items)))
    return {'process':list(dict.fromkeys(items)),'required_documents':list(dict.fromkeys(required)),'application_urls':list(dict.fromkeys(urls)),'emails':list(dict.fromkeys(EMAIL.findall(text or ''))),'phones':list(dict.fromkeys(PHONE.findall(text or '')))}
