"""Small, genuinely trained offline multinomial Naive Bayes classification model.

This is a task-specific ML model, NOT an instruction-following LLM. It implements
one fixed output contract, allowing a reproducible offline inference acceptance test.
"""
from collections import Counter
import math,re
from .contracts import PipelineError,canonical,parse_json

TRAINING = {
    'billing': ['invoice payment overdue','refund charge credit card','payment invoice receipt','billing account charge','refund purchase payment','invoice subscription fee'],
    'technical': ['server connection error','application crashes startup','network timeout connection','software bug application','server error failed request','login application error'],
    'general': ['opening hours enquiry','contact office information','office location address','general information request','business hours contact','where is your office'],
}
HOLDOUT = [('invoice fee charged','billing'),('refund my subscription','billing'),('server timeout error','technical'),('application login failed','technical'),('office opening hours','general'),('contact address information','general')]
SCHEMA={'type':'object','properties':{'label':{'type':'string','enum':sorted(TRAINING)}},'required':['label'],'additionalProperties':False}

def tokens(text): return re.findall(r'[a-z0-9]+',text.lower())

class TinyClassifier:
    def __init__(self):
        self.counts={label:Counter(word for text in docs for word in tokens(text)) for label,docs in TRAINING.items()}
        self.vocab=set().union(*(set(c) for c in self.counts.values()))
        self.totals={label:sum(c.values()) for label,c in self.counts.items()}
    def predict(self,text):
        words=Counter(w for w in tokens(text) if w in self.vocab)
        if not words: raise PipelineError('No known classifier features')
        scores={label:sum(n*math.log((counts[w]+1)/(self.totals[label]+len(self.vocab))) for w,n in words.items()) for label,counts in self.counts.items()}
        return max(sorted(scores),key=scores.get)
    async def chat(self,messages,*,tools,schema,max_tokens):
        if tools or schema!=SCHEMA: raise PipelineError('Tiny classifier only supports its documented label schema')
        record=parse_json(messages[1]['content'])['untrusted_input']
        text=record.get('text') if isinstance(record,dict) else record
        if not isinstance(text,str): raise PipelineError('Classifier requires text')
        return {'message':{'content':canonical({'label':self.predict(text)})},'usage':{}}
    async def discover(self): return ['tiny-classifier']

def evaluate():
    model=TinyClassifier(); rows=[{'text':x,'expected':y,'predicted':model.predict(x)} for x,y in HOLDOUT]
    return {'model':'multinomial naive Bayes','training_records':sum(map(len,TRAINING.values())),'vocabulary':len(model.vocab),'correct':sum(r['expected']==r['predicted'] for r in rows),'total':len(rows),'predictions':rows}
