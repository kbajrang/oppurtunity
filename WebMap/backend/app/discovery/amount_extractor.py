import re

AMOUNT_CUE=re.compile(r'(?i)\b(funding|grant|award|awards|budget|financial assistance|amount|support of|up to|maximum of|between|prize|stipend|scholarship|subsidy)\b')
SENTENCE_SPLIT=re.compile(r'(?<!\bRs\.)(?<!\bMr\.)(?<!\bMs\.)(?<!\bDr\.)(?<!\bNo\.)(?<!\bGovt\.)(?<!\bSt\.)(?<=[.!?])\s+|\n+',re.I)
VALUE=r'(?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?'
CURRENCY_RE=r'₹|rs\.?|inr|usd|us\$|\$|eur|€|gbp|£'
UNIT_RE=r'(?:crores|crore|cr|lakhs|lakh|lacs|lac|millions|million|billions|billion|thousands|thousand|k)\b'
PATTERN=re.compile(rf'(?i)(?P<currency>{CURRENCY_RE})?\s*(?P<value>{VALUE})(?:/-)?\s*(?P<unit>{UNIT_RE})?')
RANGE_PATTERN=re.compile(rf'(?i)(?:between\s+)?(?P<first>(?:{CURRENCY_RE})?\s*{VALUE}(?:/-)?\s*(?:{UNIT_RE})?)\s*(?:to|and|[-–—])\s*(?P<second>(?:{CURRENCY_RE})?\s*{VALUE}(?:/-)?\s*(?:{UNIT_RE})?)')
SCALE={'crore':10_000_000,'crores':10_000_000,'cr':10_000_000,'lakh':100_000,'lakhs':100_000,'lac':100_000,'lacs':100_000,'million':1_000_000,'millions':1_000_000,'billion':1_000_000_000,'billions':1_000_000_000,'thousand':1_000,'thousands':1_000,'k':1_000}
CURRENCIES={'₹':'INR','rs':'INR','rs.':'INR','inr':'INR','usd':'USD','us$':'USD','$':'USD','eur':'EUR','€':'EUR','gbp':'GBP','£':'GBP'}

def extract_amounts(text):
    results=[]
    for sentence in SENTENCE_SPLIT.split(text or ''):
        if not AMOUNT_CUE.search(sentence):continue
        # Preserve and normalize explicit two-ended ranges, propagating shared
        # currency (e.g. "Rs. 5-10 lakhs") and shared trailing unit across endpoints.
        for match in RANGE_PATTERN.finditer(sentence):
            left=_parse_raw(match.group('first'));right=_parse_raw(match.group('second'))
            if not left or not right:continue
            currency=left['currency'] or right['currency']
            unit=left['unit'] or right['unit']
            if not currency and not unit:continue
            left_unit=left['unit'] or right['unit']
            right_unit=right['unit'] or left['unit']
            left_val=left['raw_number']*SCALE.get(left_unit,1)
            right_val=right['raw_number']*SCALE.get(right_unit,1)
            if left_val>right_val:continue
            raw=match.group(0).strip()
            results.append({'original':raw,'value':left_val,'max_value':right_val,'range_original':raw,'currency':CURRENCIES.get(currency) if currency else None,'unit':unit or None,'evidence':sentence.strip()})
        for match in PATTERN.finditer(sentence):
            if not match.group('currency') and not match.group('unit'):continue
            raw=match.group(0).strip()
            try:number=float(match.group('value').replace(',',''))
            except (ValueError,AttributeError):continue
            unit=(match.group('unit') or '').casefold();currency=(match.group('currency') or '').casefold()
            normalized=number*SCALE.get(unit,1)
            results.append({'original':raw,'value':normalized,'max_value':None,'range_original':None,'currency':CURRENCIES.get(currency),'unit':unit or None,'evidence':sentence.strip()})
    unique=[];seen=set()
    for item in results:
        key=(item['original'].casefold(),item['evidence'])
        if key not in seen:seen.add(key);unique.append(item)
    return unique

def _parse_raw(raw):
    match=PATTERN.search(raw or '')
    if not match:return None
    unit=(match.group('unit') or '').casefold() or None
    currency=(match.group('currency') or '').casefold() or None
    try:number=float(match.group('value').replace(',',''))
    except (ValueError,AttributeError):return None
    return {'raw_number':number,'currency':currency,'unit':unit}
