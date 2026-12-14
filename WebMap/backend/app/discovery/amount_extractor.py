import re

AMOUNT_CUE=re.compile(r'(?i)\b(funding|grant|award|budget|financial assistance|amount|support of|up to|between|prize|stipend|scholarship|subsidy)\b')
VALUE=r'(?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?'
PATTERN=re.compile(rf'(?i)(?P<currency>₹|rs\.?|inr|usd|us\$|\$|eur|€|gbp|£)?\s*(?P<value>{VALUE})\s*(?P<unit>crore|crores|cr|lakh|lakhs|lac|lacs|million|millions|billion|billions|thousand|thousands|k)?')
SCALE={'crore':10_000_000,'crores':10_000_000,'cr':10_000_000,'lakh':100_000,'lakhs':100_000,'lac':100_000,'lacs':100_000,'million':1_000_000,'millions':1_000_000,'billion':1_000_000_000,'billions':1_000_000_000,'thousand':1_000,'thousands':1_000,'k':1_000}
CURRENCIES={'₹':'INR','rs':'INR','rs.':'INR','inr':'INR','usd':'USD','us$':'USD','$':'USD','eur':'EUR','€':'EUR','gbp':'GBP','£':'GBP'}

def extract_amounts(text):
    results=[]
    for sentence in re.split(r'(?<=[.!?])\s+|\n+',text or ''):
        if not AMOUNT_CUE.search(sentence):continue
        for match in PATTERN.finditer(sentence):
            if not match.group('currency') and not match.group('unit'):continue
            raw=match.group(0).strip()
            try:number=float(match.group('value').replace(',',''))
            except (ValueError,AttributeError):continue
            unit=(match.group('unit') or '').casefold();currency=(match.group('currency') or '').casefold()
            normalized=number*SCALE.get(unit,1)
            results.append({'original':raw,'value':normalized,'max_value':None,'range_original':None,'currency':CURRENCIES.get(currency),'unit':unit or None,'evidence':sentence.strip()})
        # Preserve and normalize explicit two-ended ranges. The stored original
        # range remains the user-verifiable value; the numeric endpoints support
        # filtering without guessing from unrelated numbers in the sentence.
        range_pattern=re.compile(rf'(?i)(?:between\s+)?(?P<first>(?:₹|rs\.?|inr|usd|us\$|\$|eur|€|gbp|£)?\s*{VALUE}\s*(?:crore|crores|cr|lakh|lakhs|lac|lacs|million|millions|billion|billions|thousand|thousands|k)?)\s*(?:to|and|[-–])\s*(?P<second>(?:₹|rs\.?|inr|usd|us\$|\$|eur|€|gbp|£)?\s*{VALUE}\s*(?:crore|crores|cr|lakh|lakhs|lac|lacs|million|millions|billion|billions|thousand|thousands|k))')
        for match in range_pattern.finditer(sentence):
            left=_parse_value(match.group('first'));right=_parse_value(match.group('second'))
            if not left or not right:continue
            raw=match.group(0).strip()
            results.append({'original':raw,'value':left['value'],'max_value':right['value'],'range_original':raw,'currency':left['currency'] or right['currency'],'unit':left['unit'] or right['unit'],'evidence':sentence.strip()})
    unique=[];seen=set()
    for item in results:
        key=(item['original'].casefold(),item['evidence'])
        if key not in seen:seen.add(key);unique.append(item)
    return unique

def _parse_value(raw):
    match=PATTERN.search(raw or '')
    if not match:return None
    unit=(match.group('unit') or '').casefold();currency=(match.group('currency') or '').casefold()
    try:number=float(match.group('value').replace(',',''))
    except (ValueError,AttributeError):return None
    return {'value':number*SCALE.get(unit,1),'currency':CURRENCIES.get(currency),'unit':unit or None}
