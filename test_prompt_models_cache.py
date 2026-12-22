import unittest
from platform_modules.prompt_models_cache import PromptModelsCache,demo,template,schema_issues
class PromptDemoTests(unittest.TestCase):
    def test_scope_and_rollback(self):
        m=PromptModelsCache();a={"org":"a","actor":"eng"};b={"org":"b","actor":"eng"}
        for t in ["One {x}","Two {x}"]:m.dispatch(49,{"id":"p","text":t},a)
        self.assertEqual(m.dispatch(52,{"ids":["p"],"values":{"x":"ok"}},a)["rendered"],"Two ok")
        with self.assertRaises(ValueError):m.dispatch(52,{"ids":["p"],"values":{"x":"ok"}},b)
        m.dispatch(51,{"id":"p","revision":1},a)
        self.assertEqual(m.dispatch(52,{"ids":["p"],"values":{"x":"ok"}},a)["rendered"],"One ok")
    def test_schema(self):
        self.assertEqual(template("{x}",{"x":"{unexpanded}"}),"{unexpanded}")
        with self.assertRaises(ValueError):template("{x}",{})
        schema={"type":"object","required":["n"],"properties":{"n":{"type":"integer"}},"additionalProperties":False}
        self.assertEqual(schema_issues({"n":1},schema),[])
        self.assertTrue(schema_issues({"n":True,"extra":1},schema))
        with self.assertRaises(ValueError):schema_issues({},{"$ref":"external"})
    def test_demo(self):
        d=demo();self.assertEqual(d["fallback"]["model"],"sim-alt");self.assertTrue(d["fallback"]["simulated"]);self.assertTrue(d["schema_validation"]["valid"]);self.assertTrue(d["cache_hit"]["hit"]);self.assertFalse(d["tenant_isolation"]["hit"]);self.assertEqual(d["analytics"],{"hits":1,"misses":1})
    def test_cache_policy_revision_and_invalidation(self):
        m=PromptModelsCache();ctx={"org":"org","actor":"actor"};p={"key":"x","model":"sim-default","model_version":1,"prompt_revision":1,"policy_revision":1,"value":"fixture"}
        self.assertFalse(m.dispatch(67,p,ctx)["hit"]);self.assertTrue(m.dispatch(67,p,ctx)["hit"]);self.assertFalse(m.dispatch(67,{**p,"policy_revision":2},ctx)["hit"]);self.assertEqual(m.dispatch(71,{},ctx)["removed"],2);self.assertFalse(m.dispatch(67,p,ctx)["hit"])
