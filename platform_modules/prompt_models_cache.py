"""Fixed local demo of prompt assets, deterministic adapters and scoped caches."""
import hashlib
import json
import re
VAR=re.compile(r"\{([A-Za-z_][A-Za-z_0-9]*)\}")
def canonical(v):return json.dumps(v,sort_keys=True,separators=(",",":"),allow_nan=False)
def template(text,values):
    def sub(m):
        k=m.group(1)
        if k not in values:raise ValueError("missing variable: "+k)
        return values[k] if isinstance(values[k],str) else canonical(values[k])
    return VAR.sub(sub,text)
def schema_issues(value,schema,path="$"):
    if not isinstance(schema,dict) or set(schema)-{"type","properties","required","items","enum","additionalProperties"}:raise ValueError("unsupported schema keyword")
    types={"object":dict,"array":list,"string":str,"integer":int,"number":(int,float),"boolean":bool,"null":type(None)}
    t=schema.get("type")
    if t is not None and t not in types:raise ValueError("unsupported schema type")
    if t and (not isinstance(value,types[t]) or (t in ("integer","number") and isinstance(value,bool))):return [path+": expected "+t]
    errors=[]
    if "enum" in schema and canonical(value) not in [canonical(v) for v in schema["enum"]]:errors.append(path+": not in enum")
    if isinstance(value,dict):
        props=schema.get("properties",{})
        for k in schema.get("required",[]):
            if k not in value:errors.append(path+"."+k+": required")
        for k,v in value.items():
            if k in props:errors+=schema_issues(v,props[k],path+"."+k)
            elif schema.get("additionalProperties") is False:errors.append(path+"."+k+": unexpected")
    if isinstance(value,list) and "items" in schema:
        for i,v in enumerate(value):errors+=schema_issues(v,schema["items"],path+"["+str(i)+"]")
    return errors
class PromptModelsCache:
    def __init__(self):
        self.prompts={};self.active={};self.models={};self.cache={};self.stats={}
    def dispatch(self,feature,payload,context):
        org=context.get("org");actor=context.get("actor")
        if not isinstance(org,str) or not org or not isinstance(actor,str) or not actor:raise ValueError("trusted scope required")
        scope=(org,actor);p=payload;key=scope+(p.get("id",""),)
        if feature==49:
            if not isinstance(p.get("id"),str) or not p["id"] or not isinstance(p.get("text"),str):raise ValueError("id and text required")
            versions=self.prompts.setdefault(key,[]);versions.append(p["text"]);self.active[key]=len(versions);return {"revision":len(versions)}
        if feature==50:return {"rendered":template(p["text"],p["values"])}
        if feature==51:
            v=p["revision"];versions=self.prompts.get(key,[])
            if type(v) is not int or not 1<=v<=len(versions):raise ValueError("unknown revision")
            self.active[key]=v;return {"active":v}
        if feature==52:
            if not isinstance(p["ids"],list) or len(p["ids"])>20:raise ValueError("invalid prompt ids")
            chunks=[]
            for i in p["ids"]:
                k=scope+(i,)
                if k not in self.prompts:raise ValueError("unknown prompt")
                chunks.append(template(self.prompts[k][self.active[k]-1],p.get("values",{})))
            return {"rendered":"\n".join(chunks)}
        if feature in (53,56,57,60,61,63):
            model=p.get("model","sim-default");candidates=p.get("candidates",[model]);unavailable=set(p.get("simulated_unavailable",[]))
            known={"sim-default","sim-alt"}|{k[2] for k,v in self.models.items() if k[:2]==scope and v["active"]}
            if feature in (53,56,57,63):candidates=[model]
            allowed=[m for m in candidates if m in known and m not in unavailable]
            if not allowed:raise ValueError("no available simulator")
            def run(m,text):return {"model":m,"simulated":True,"output":hashlib.sha256(canonical([m,text]).encode()).hexdigest()[:12]}
            if feature==56:return {"runs":[run(model,t) for t in p["variants"]]}
            if feature==63:
                runs=[run(model,t) for t in p["fixtures"]];return {"runs":runs,"fixture_count":len(runs),"simulated":True,"real_performance_claim":False}
            return run(allowed[0],p.get("text",""))
        if feature==54:return {"candidate":" ".join(p["text"].split()),"automatic_promotion":False,"quality_improvement_unverified":True}
        if feature==55:
            issues=schema_issues(p["value"],p["schema"]);return {"errors":issues,"valid":not issues}
        if feature==58:
            if not isinstance(p.get("id"),str) or not p["id"] or p["id"] in ("sim-default","sim-alt") or key in self.models:raise ValueError("new simulator id required")
            self.models[key]={"active":True,"version":1,"config":{}};return dict(self.models[key])
        if feature in (59,62,64):
            if key not in self.models:raise ValueError("unknown simulator")
            m=self.models[key]
            if feature==59:m["config"]=json.loads(canonical(p["config"]))
            if feature==62:
                if type(p["active"]) is not bool:raise ValueError("active must be bool")
                m["active"]=p["active"]
            if feature==64:m["version"]+=1
            return json.loads(canonical(m))
        if feature in (67,69,70):
            kind={67:"exact",69:"embedding_fixture",70:"retrieval_fixture"}[feature]
            fields=["key","model","model_version","prompt_revision","policy_revision"]
            if any(f not in p for f in fields):raise ValueError("cache scope metadata required")
            cachekey=scope+(kind,hashlib.sha256(canonical([p[f] for f in fields]).encode()).hexdigest())
            stats=self.stats.setdefault(scope,{"hits":0,"misses":0})
            if cachekey in self.cache:stats["hits"]+=1;return {"hit":True,"value":json.loads(canonical(self.cache[cachekey]))}
            stats["misses"]+=1
            if "value" in p:self.cache[cachekey]=json.loads(canonical(p["value"]))
            return {"hit":False}
        if feature==71:
            keys=[k for k in self.cache if k[:2]==scope]
            for k in keys:del self.cache[k]
            return {"removed":len(keys)}
        if feature==72:return dict(self.stats.get(scope,{"hits":0,"misses":0}))
        if feature in (65,66,68):return {"status":"planned","reason":"provider-dependent prefix/KV or semantic similarity not implemented"}
        raise ValueError("unknown feature")
def demo():
    m=PromptModelsCache();c={"org":"synthetic","actor":"engineer"}
    m.dispatch(49,{"id":"greet","text":"Hello {name}"},c)
    m.dispatch(49,{"id":"greet","text":"Welcome {name}"},c)
    rollback=m.dispatch(51,{"id":"greet","revision":1},c)
    composed=m.dispatch(52,{"ids":["greet"],"values":{"name":"Demo"}},c)
    fallback=m.dispatch(61,{"candidates":["sim-default","sim-alt"],"simulated_unavailable":["sim-default"],"text":composed["rendered"]},c)
    check=m.dispatch(55,{"value":fallback,"schema":{"type":"object","required":["simulated"],"properties":{"simulated":{"type":"boolean"}}}},c)
    q={"key":"sample","model":"sim-alt","model_version":1,"prompt_revision":1,"policy_revision":1,"value":fallback}
    miss=m.dispatch(67,q,c);hit=m.dispatch(67,q,c)
    isolation=m.dispatch(67,{k:v for k,v in q.items() if k!="value"},{"org":"other","actor":"engineer"})
    return {"rollback":rollback,"rendered":composed,"fallback":fallback,"schema_validation":check,"cache_miss":miss,"cache_hit":hit,"tenant_isolation":isolation,"analytics":m.dispatch(72,{},c),"limitations":"Synthetic in-memory simulator; no provider calls or real token/cost/latency claims."}
