import re
from datetime import date
from .date_extractor import extract_dates

def detect_status(text,deadline,today=None):
    today=today or date.today();value=' '.join((text or '').casefold().split())
    rolling=any(x in value for x in ('rolling applications','rolling basis','applications accepted throughout the year','no fixed deadline','apply at any time'))
    upcoming=any(x in value for x in ('applications open on','application opens on','call opens','opening soon','will open on','expected to open'))
    explicit_closed=any(x in value for x in ('applications closed','call has closed','submission period ended','deadline has passed','no longer accepting applications','closed for applications'))
    explicit_open=any(x in value for x in ('applications are open','application is open','now open','apply now','accepting applications','applications invited','submit your application','applications accepted'))
    history=any(x in value for x in ('historical','archive','archived','previous year','last year','past edition','previous edition','past recipients','annual report','for reference only'))
    negative=any(x in value for x in ('no funding is available','not accepting applications','not open for applications','does not provide funding','funding was not provided'))
    dates=extract_dates(text)
    start_date=next((d['normalized'] for d in dates['starts'] if d.get('normalized')),None)
    if negative:return {'status':'Unknown','evidence':_sentence_with(text,('no funding is available','not accepting applications','not open for applications','does not provide funding','funding was not provided')),'rule':'R-NEGATIVE'}
    if history and not upcoming:return {'status':'Historical','evidence':_sentence_with(text,('historical','archive','archived','previous year','last year','past edition','previous edition','past recipients','annual report','for reference only')),'rule':'R-HISTORICAL'}
    if explicit_closed:return {'status':'Closed','evidence':_sentence_with(text,('applications closed','call has closed','submission period ended','deadline has passed','no longer accepting applications','closed for applications')),'rule':'R-STATUS-EXPLICIT'}
    if deadline:
        try:deadline_date=date.fromisoformat(deadline)
        except ValueError:deadline_date=None
        if deadline_date and deadline_date<today:return {'status':'Closed','evidence':next((d['evidence'] for d in dates['deadlines'] if d['normalized']==deadline),_sentence_with(text,('deadline','last date','closing date'))),'rule':'R-STATUS-DEADLINE'}
    if upcoming or (start_date and date.fromisoformat(start_date)>today):return {'status':'Upcoming','evidence':next((d['evidence'] for d in dates['starts'] if d['normalized']==start_date),_sentence_with(text,('applications open on','application opens on','call opens','opening soon','will open on','expected to open'))),'rule':'R-STATUS-EXPLICIT'}
    if rolling and explicit_open:return {'status':'Rolling','evidence':_sentence_with(text,('rolling applications','rolling basis','applications accepted throughout the year','no fixed deadline','apply at any time')),'rule':'R-STATUS-EXPLICIT'}
    if history and not explicit_open:return {'status':'Historical','evidence':_sentence_with(text,('historical','archive','archived','previous year','last year','past edition','previous edition','past recipients','annual report','for reference only')),'rule':'R-HISTORICAL'}
    if explicit_open and (not deadline or not _past(deadline,today)):
        return {'status':'Open','evidence':_sentence_with(text,('applications are open','application is open','now open','apply now','accepting applications','applications invited','submit your application','applications accepted')),'rule':'R-STATUS-EXPLICIT'}
    if explicit_open and deadline and _past(deadline,today):return {'status':'Closed','evidence':next((d['evidence'] for d in dates['deadlines'] if d['normalized']==deadline),_sentence_with(text,('deadline','last date','closing date'))),'rule':'R-STATUS-DEADLINE'}
    if deadline:return {'status':'Needs verification','evidence':next((d['evidence'] for d in dates['deadlines'] if d['normalized']==deadline),'A deadline is stated, but current application availability is not confirmed.'),'rule':'R-STATUS-DEADLINE'}
    return {'status':'Unknown','evidence':None,'rule':'R-STATUS-EXPLICIT'}

def _sentence_with(text,phrases):
    parts=re.split(r'(?<=[.!?])\s+|\n+',text or '')
    return next((sentence.strip() for sentence in parts if any(phrase in ' '.join(sentence.casefold().split()) for phrase in phrases)),(text or '').strip()[:500])

def _past(value,today):
    try:return date.fromisoformat(value)<today
    except ValueError:return False
