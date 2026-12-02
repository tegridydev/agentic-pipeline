"""Typed contracts for practical specialised templates."""
# Narrow contracts for the specialised templates. The model's facts still require review.
def _object(properties, *, strict=True):
    return {'type':'object','properties':properties,'required':list(properties),'additionalProperties':not strict}

def _text(maximum, minimum=1):
    return {'type':'string','minLength':minimum,'maxLength':maximum}

SEVERITY_SCHEMA=_object({'severity':{'type':'string','enum':['TRACE','DEBUG','INFO','WARN','ERROR','FATAL']}},strict=False)
LATENCY_SCHEMA=_object({'latency_ms':{'type':'number','minimum':0}},strict=False)
TICKET_INPUT=_object({'ticket_id':_text(128),'text':_text(10000)},strict=False)
MEETING_INPUT=_object({'meeting_id':_text(128),'text':_text(10000)},strict=False)
TICKET_OUTPUT=_object({'ticket_id':_text(128),'category':{'type':'string','enum':['access','billing','bug','feature','other','unknown']},'impact':{'type':'string','enum':['individual','multiple_users','service_wide','unknown']},'urgency':{'type':'string','enum':['low','normal','high','unknown']},'summary':_text(500),'evidence':_text(500,0)})
MEETING_OUTPUT=_object({'meeting_id':_text(128),'actions':{'type':'array','maxItems':5,'items':_object({'task':_text(300),'owner':_text(128,0),'due_date':_text(128,0),'evidence':_text(500)})}})


