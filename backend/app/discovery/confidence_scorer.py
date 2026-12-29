def score_candidate(signals,weights,completeness_weights):
    score=sum(int(weights.get(key,0)) for key,value in signals.items() if value)
    # Cap each evidence dimension so repeated keyword occurrences do not inflate the score.
    confidence=max(0,min(100,score))
    complete=sum(int(completeness_weights.get(key,0)) for key,value in signals.get('fields',{}).items() if value)
    completeness=max(0,min(100,complete))
    reasons=[reason for reason in signals.get('reasons',[]) if reason]
    return confidence,completeness,reasons
