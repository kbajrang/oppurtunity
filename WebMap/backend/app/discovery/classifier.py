import re
from .normalization import normalize, sentences
from .evidence_extractor import matched_phrases, opportunity_evidence, clean_rule_ids
from .date_extractor import extract_dates
from .amount_extractor import extract_amounts
from .eligibility_extractor import extract_eligibility
from .application_extractor import extract_application
from .status_detector import detect_status
from .confidence_scorer import score_candidate

GENERIC_HEADINGS={'funding','grants','opportunities','schemes','apply','applications','careers','research','about','programme','program','details','eligibility'}
ORG_PATTERNS=[
  re.compile(r'\b(?:offered|provided|administered|implemented|funded|supported)\s+by\s+(?:the\s+)?([A-Z][\w&.,() -]{2,80})',re.I),
  re.compile(r'\b((?:Ministry|Department|Foundation|Corporation|University|Organisation|Organization|Trust|Council|Board)\s+of\s+[A-Z][A-Za-z&.,() -]{2,70})')
]
ORG_STOP_RE=re.compile(r'\s+(?:to\s+(?:support|promote|provide|encourage|fund|help|enable|assist|develop|create|establish|facilitate)|for\s+(?:the|a|an|all|research|projects|funding)|which\b|that\b|is\b|are\b|was\b|were\b|has\b|have\b|in\s+collaboration|under\s+the)\b|(?<!\bGovt)(?<!\bSt)(?<!\bDr)(?<!\bNo)\.\s|\.$|;',re.I)
SLUG_HEADING_RE=re.compile(r'^[a-z0-9]+(?:[-_][a-z0-9]+)+$',re.I)
SLUG_NOISE_RE=re.compile(r'(?i)(?:^|[-_])(tab|pane|panel|accordion|section|modal|card|box|col|row|collapse|wrapper|container)(?:$|[-_])')
GEO=re.compile(r'(?i)\b(India|across India|national|statewide|rural India|Telangana|Andhra Pradesh|Karnataka|Tamil Nadu|Kerala|Maharashtra|Odisha|Rajasthan|Gujarat|Madhya Pradesh|Uttar Pradesh|Assam|Himachal Pradesh|Jammu and Kashmir|international|global)\b')
DURATION=re.compile(r'(?i)\b(?:for\s+)?\d+(?:\.\d+)?\s*(?:months?|years?|weeks?)\b')
BENEFICIARY=re.compile(r'(?i)\b(farmers?|students?|researchers?|early career researchers?|nonprofits?|non-profit organisations?|ngos?|women|tribal communities|indigenous communities|startups?|small businesses|young professionals?|graduates?)\b')

def classify_group(group,keywords,rules,today=None):
    text=group['text'][:500_000]
    if not text.strip():return None
    # Only registered opportunity categories participate in category matching;
    # status and intent dictionaries are signals, never categories.
    from .engine import CATEGORY_LABELS
    all_categories={key:matched_phrases(text,keywords.get(key,[])) for key in keywords.get('category_labels',CATEGORY_LABELS)}
    category_hits={key:values for key,values in all_categories.items() if values}
    if not category_hits:return None
    evidence=opportunity_evidence(text,[p for values in category_hits.values() for p in values],keywords.get('intent',{}),keywords.get('negative_context',[]))
    if not evidence['intent_hits'] or evidence['negative_hits']:return None
    # Specific phrases outrank generic terms so a CSR grant is not reduced to a generic grant.
    heading_text=' '.join((group.get('heading') or '',group.get('title') or ''))
    category=sorted(category_hits,key=lambda key:(bool(matched_phrases(heading_text,category_hits[key])),max(len(normalize(p)) for p in category_hits[key]),len(category_hits[key]),key),reverse=True)[0]
    intent_hits=evidence['intent_hits']
    deadline_data=extract_dates(text);deadlines=deadline_data['deadlines'];starts=deadline_data['starts']
    deadline=deadlines[0]['normalized'] if deadlines else None
    amount_matches=extract_amounts(text);amount=next((item for item in amount_matches if item.get('max_value') is not None),amount_matches[0] if amount_matches else None)
    eligibility=extract_eligibility(text)
    links=group.get('links',[])
    application=extract_application(text,links)
    explicit_intent=bool(intent_hits)
    application_instruction=bool(application['process'])
    status=detect_status(text,deadline,today)
    detail_support=bool(eligibility or amount or deadlines or group.get('has_table') or application['required_documents'])
    if not explicit_intent or not (detail_support or application_instruction or status['status']=='Historical'):return None
    title=_title(group,category,text)
    description=_description(text,category_hits[category],intent_hits)
    organisation=_organisation(text)
    geography=list(dict.fromkeys(match.group(0) for match in GEO.finditer(text)))
    beneficiaries=list(dict.fromkeys(match.group(0) for match in BENEFICIARY.finditer(text)))
    duration=next(iter(DURATION.findall(text)),None)
    source_host=(group.get('source_url') or '').split('/')[2].lower() if '://' in (group.get('source_url') or '') else ''
    official=source_host.endswith(('.gov','.gov.in','.edu','.ac.in'))
    active_phrase=any(p in normalize(text) for p in keywords.get('open_status',[]))
    signals={
      'category_phrase':bool(category_hits[category]),'opportunity_intent':bool(intent_hits),
      'application_instruction':application_instruction,'eligibility':bool(eligibility),'funding_amount':bool(amount),
      'deadline':bool(deadlines),'application_url':bool(application['application_urls']),'official_source':official,
      'programme_description':bool(description),
      'fields':{'organisation':organisation,'description':description,'funding':amount,'eligibility':eligibility,'geography':geography,'beneficiaries':beneficiaries,'application_process':application_instruction,'deadline':deadline,'contact':application['emails'] or application['phones']},
      'reasons':_reasons(category_hits[category],intent_hits,eligibility,amount,deadlines,application_instruction,official,status['status'])
    }
    confidence,completeness,reasons=score_candidate(signals,rules['weights'],rules['completeness_weights'])
    if confidence<int(rules.get('minimum_score',32)):return None
    description_evidence=[s for s in sentences(text) if s==description]
    matched_keywords=list(dict.fromkeys(category_hits[category]+intent_hits))
    facts={
      'title':title,'category':category,'subcategory':_subcategory(category,category_hits[category]),'organisation':organisation,
      'description':description,'funding_amount_original':amount['original'] if amount else None,'funding_amount_value':amount['value'] if amount else None,'funding_amount_max_value':amount.get('max_value') if amount else None,'funding_amount_range_original':amount.get('range_original') if amount else None,
      'currency':amount['currency'] if amount else None,'eligibility':'; '.join(eligibility) if eligibility else None,
      'geographic_coverage':', '.join(geography) if geography else None,'target_beneficiaries':', '.join(beneficiaries) if beneficiaries else None,
      'application_process':'; '.join(application['process']) if application['process'] else None,
      'required_documents':application['required_documents'],'application_start_date':starts[0]['normalized'] if starts else None,
      'deadline_original':deadlines[0]['original'] if deadlines else None,'deadline_date':deadline,
      'programme_duration':duration,'contact_email':application['emails'][0] if application['emails'] else None,
      'contact_phone':application['phones'][0] if application['phones'] else None,
      'application_url':application['application_urls'][0] if application['application_urls'] else None,
      'status':status['status'],'status_evidence':status['evidence'],'confidence':confidence,'completeness':completeness,
      'explanation':'; '.join(reasons),'matched_keywords':matched_keywords,
      'rule_ids':clean_rule_ids(['R-CATEGORY-CONTEXT','R-INTENT-CALL' if any(p in intent_hits for p in keywords.get('intent',{}).get('call',[])) else 'R-INTENT-APPLY','R-DETAIL-SUPPORT',status['rule']]),
      'evidence':_evidence(group,text,category_hits[category],intent_hits,eligibility,amount,deadlines,application,status)
    }
    return facts

def _is_slug_noise(heading):
    return bool(heading and ' ' not in heading and SLUG_HEADING_RE.match(heading) and SLUG_NOISE_RE.search(heading))

def _title(group,category,text):
    heading=(group.get('heading') or group.get('title') or '').strip()
    if heading and len(heading)<150 and normalize(heading) not in GENERIC_HEADINGS and not _is_slug_noise(heading):return heading
    for sentence in sentences(text):
        m=re.search(r'(?i)(?:applications? (?:are )?invited for|call for (?:proposals|applications) (?:for|on)|grant (?:for|to)|scheme for|recruitment for|fellowship in|funding for)\s+(.{8,130})',sentence)
        if m:return m.group(1).strip(' .:;')
    if _is_slug_noise(heading):
        cleaned=re.sub(r'[-_]+',' ',SLUG_NOISE_RE.sub('',heading)).strip().title()
        if cleaned:return cleaned
    return heading or (sentences(text)[0][:130] if sentences(text) else 'Untitled opportunity')

def _description(text,category_hits,intents):
    sentences_found=sentences(text)
    ranked=[]
    for sentence in sentences_found:
        norm=normalize(sentence);score=sum(3 for phrase in category_hits if normalize(phrase) in norm)+sum(4 for phrase in intents if normalize(phrase) in norm)
        if len(sentence)>35 and score:ranked.append((score,len(sentence),sentence))
    if not ranked:return next((s for s in sentences_found if len(s)>35),None)
    return sorted(ranked,key=lambda x:(-x[0],-min(x[1],260)))[0][2][:1000]

def _organisation(text):
    for pattern in ORG_PATTERNS:
        m=pattern.search(text)
        if m:
            raw=(m.group(1) if m.lastindex else m.group(0)).strip(' .,:;')
            cleaned=ORG_STOP_RE.split(raw,1)[0].strip(' .,:;')
            if 3<=len(cleaned)<=80:return cleaned
    return None

def _subcategory(category,terms):return terms[0] if terms else category

def _reasons(category_hits,intents,eligibility,amount,deadlines,application,official,status):
    reasons=['matched '+', '.join(category_hits[:3]),'contains '+', '.join(intents[:3])]
    if eligibility:reasons.append('eligibility criteria present')
    if amount:reasons.append('funding amount present')
    if deadlines:reasons.append('application deadline present')
    if application:reasons.append('application instructions present')
    if official:reasons.append('source uses an official government or education domain')
    reasons.append('status classified as '+status.lower())
    return reasons

def _evidence(group,text,category_terms,intent_terms,eligibility,amount,deadlines,application,status):
    output=[]
    for item in group.get('records',[]):
        value=item.get('text') or ''
        if not value:continue
        term_hits=matched_phrases(value,category_terms+intent_terms)
        if term_hits:
            output.append({'field_name':'classification','text':value[:4000],'matched_keywords':term_hits,'rule_ids':['R-CATEGORY-CONTEXT','R-INTENT-APPLY']})
    for field,values in [('eligibility',eligibility),('funding', [amount['evidence']] if amount else []),('deadline',[d['evidence'] for d in deadlines]),('application',application['process']),('required_documents',application['required_documents']),('contact',application['emails']+application['phones']),('status',[status['evidence']] if status['evidence'] else [])]:
        for value in values:
            output.append({'field_name':field,'text':value,'matched_keywords':[],'rule_ids':[status['rule']] if field=='status' else ['R-DETAIL-SUPPORT']})
    for url in application['application_urls']:
        output.append({'field_name':'application_url','text':url,'matched_keywords':[],'rule_ids':['R-APPLICATION-LINK']})
    for field,value in [('description',_description(text,category_terms,intent_terms))]:
        if value:output.append({'field_name':field,'text':value,'matched_keywords':[],'rule_ids':['R-CATEGORY-CONTEXT','R-INTENT-APPLY']})
    for field,pattern in [('geographic_coverage',GEO),('target_beneficiaries',BENEFICIARY)]:
        for match in pattern.finditer(text):
            sentence=next((s for s in sentences(text) if match.group(0).casefold() in s.casefold()),match.group(0))
            output.append({'field_name':field,'text':sentence,'matched_keywords':[],'rule_ids':['R-CATEGORY-CONTEXT']})
    organisation=_organisation(text)
    if organisation:
        sentence=next((s for s in sentences(text) if organisation.casefold() in s.casefold()),organisation)
        output.append({'field_name':'organisation','text':sentence,'matched_keywords':[],'rule_ids':['R-CATEGORY-CONTEXT']})
    dedup={}
    for item in output:
        key=(item['field_name'],item['text']);dedup.setdefault(key,item)
    return list(dedup.values())
