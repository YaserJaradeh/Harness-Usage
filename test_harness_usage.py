from contextlib import closing, redirect_stdout
import io
from unittest.mock import patch
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
import harness_usage as u

def lines(path,*records):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text("\n".join(map(json.dumps,records)),encoding="utf-8")

class UsageTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
    def test_codex_no_double_count(self):
        p={"input_tokens":120,"cached_input_tokens":50,"output_tokens":10,"reasoning_output_tokens":3}
        q={k:2*v for k,v in p.items()}
        def ev(t,**p):return {"type":t,"timestamp":"2026-12-01T00:00:00Z","payload":p}
        lines(self.root/"sessions/log.jsonl",ev("session_meta",id="s"),
              ev("turn_context",turn_id="1",model="gpt-6.2-sol"),
              ev("token_usage_record",turn_id="1",response_id="r",usage=p),
              ev("event_msg",type="token_count",info={"total_token_usage":p}),
              ev("event_msg",type="token_count",info={"total_token_usage":q}),
              ev("event_msg",type="token_count",info={"total_token_usage":q}))
        d=u.Data("codex");u.codex(self.root,d,False)
        x=u.summarize(d,u.RATES,"gpt-6.2-sol",None,None)
        self.assertEqual((x["sessions"],x["events"],x["tokens"]["input"],x["tokens"]["output"]),(1,2,240,20))
        self.assertEqual(x["tokens"]["reasoning"],6)
        self.assertEqual(u.summarize(d,u.RATES,"gpt-6.2-sol",u.stamp("2026-12-02T00:00:00Z"),None)["sessions"],0)
    def test_claude_merge_and_attribution(self):
        r={"type":"assistant","sessionId":"s","timestamp":"2026-12-01T00:00:00Z"}
        def msg(i):return dict(r,message={"id":"m","model":"claude","usage":{"input_tokens":100,"cache_read_input_tokens":10,"cache_creation_input_tokens":5,"output_tokens":i}})
        lines(self.root/"projects/log.jsonl",msg(2),msg(9),
              {"type":"bridge-session","ownerOrganizationUuid":"abcdef12-0","sessionId":"s"})
        d=u.Data("claude");u.claude([("",self.root)],d,False)
        x=u.summarize(d,u.RATES,"gpt-6.2-sol",None,None)
        self.assertEqual((x["tokens"]["input"],x["tokens"]["output"]),(115,9))
        self.assertEqual(x["by_profile"]["Org abcdef12"]["sessions"],1)
        self.assertIsNone(x["openai_api_usd"])
        self.assertGreater(x["reference_usd"],0)
    def test_opencode_sqlite(self):
        p=self.root/"opencode.db"
        with closing(sqlite3.connect(p)) as db:
            db.executescript("create table session_v2(id,time_created,time_updated); create table session_message(session_id,time_created,type,data); create table session_part(session_id,time_created,type,data);")
            db.execute("insert into session_v2 values('s',1,2)")
            db.execute("insert into session_message values('s',2,'assistant',?)",(json.dumps({"model":{"id":"gpt-6.2-sol"},"tokens":{"input":10,"output":2,"reasoning":3,"cache":{"read":5,"write":2}}}),))
            db.execute("insert into session_part values('s',2,'tool','{\"name\":\"read\"}')")
            db.commit()
        d=u.Data("opencode");u.opencode(p,d,True)
        x=u.summarize(d,u.RATES,"gpt-6.2-sol",None,None)
        self.assertEqual((x["tokens"]["input"],x["tokens"]["output"]),(17,5))
        self.assertEqual(x["tools"],{"read":1})
    def test_opencode_provider_split_and_session_overlap(self):
        d=u.Data("opencode")
        def row(sid,ts,provider,count,nested=True):
            model={"id":"openai/gpt-6.2-sol","providerID":provider}
            payload={"model":model} if nested else {"modelID":model["id"],"providerID":provider}
            payload["tokens"]={"input":count}
            u.read_oc_row(d,sid,ts,json.dumps(payload))
        row("mixed",100,"openrouter",100)
        row("mixed",101,"openai",30,False)
        row("only-router",102,"openrouter",10)
        row("unknown",103,"",5)
        row("no-metrics",104,"opencode",0)
        d.mark("no-assistant",100)
        x=u.summarize(d,u.RATES,"gpt-6.2-sol",None,None)
        buckets=x["by_provider"]
        self.assertEqual((x["sessions"],x["multi_provider_sessions"],x["sessions_without_provider"]),(5,1,2))
        self.assertEqual((buckets["openrouter"]["sessions"],buckets["openai"]["sessions"]),(2,1))
        self.assertEqual(buckets["openrouter"]["model_ids"],["openai/gpt-6.2-sol"])
        self.assertEqual(buckets["opencode"]["sessions"],1)
        self.assertIsNone(buckets["opencode"]["tokens"])
        self.assertEqual(buckets["(unknown)"]["tokens"]["input"],5)
        self.assertEqual(sum(b["tokens"]["total"] for b in buckets.values() if b["tokens"]),x["tokens"]["total"])
        filtered=u.summarize(d,u.RATES,"gpt-6.2-sol",101,102)
        self.assertEqual(filtered["multi_provider_sessions"],0)
        self.assertEqual(list(filtered["by_provider"]),["openai"])

    def test_chatgpt_no_fake_counts(self):
        p=self.root/"conversations.json"
        p.write_text(json.dumps([{"id":"s","mapping":{"a":{"message":{"author":{"role":"assistant"},"metadata":{"model_slug":"gpt-6.2-sol"}}}}}]))
        d=u.Data("chatgpt");u.chatgpt(p,d)
        x=u.summarize(d,u.RATES,"gpt-6.2-sol",None,None)
        self.assertEqual((x["sessions"],x["models"]),(1,1))
        self.assertIsNone(x["tokens"])
    def test_long_context_rate(self):
        t=u.Tokens(fresh=300000,output=10000)
        self.assertAlmostEqual(u.dollars(t,"gpt-6.2-sol",u.RATES),1.35)


    def test_relative_week_month_and_conflict(self):
        self.assertEqual(u.relative_window("day",None,None,1000000),(913600,1000000))
        self.assertEqual(u.relative_window("week",None,None,1000000),(395200,1000000))
        self.assertEqual(u.relative_window("month",None,3000000),(408000,3000000))
        with self.assertRaises(ValueError):
            u.relative_window("week",123,None,1000000)

    def test_provider_not_confused_by_openai_model_on_openrouter(self):
        model="openai/gpt-6.2-sol"
        usage=u.Tokens(fresh=1_000_000,output=100,reasoning=25)
        catalog={model:{"prompt":"0.000003","completion":"0.00002","internal_reasoning":"0.00003"}}
        payload={"data":[dict(id=model,pricing=catalog[model])]}
        with patch.object(u.pricing,"urlopen",return_value=io.BytesIO(json.dumps(payload).encode())) as fake:
            live,snapshot,status=u.router_catalog(False)
        self.assertEqual(status,"live")
        self.assertEqual(fake.call_args.args[0].full_url,u.ROUTER_URL)
        self.assertFalse(fake.call_args.args[0].has_header("Authorization"))
        a,b=u.provider_price("opencode","openrouter",model,usage,u.RATES,live,snapshot)
        self.assertAlmostEqual(a,3.00225); self.assertEqual(b,"OpenRouter live")
        self.assertIsNone(u.provider_price("opencode","openrouter",model,usage,u.RATES,{}, {})[0])

    def test_anthropic_one_hour_write_and_router_snapshot(self):
        t=u.Tokens(write=1_000_000,cache_write_hour=1_000_000)
        self.assertEqual(u.provider_price("claude","anthropic","claude-opus-5-5",t,u.RATES,{},{}),(8,"Anthropic Standard"))
        with patch.object(u.pricing,"urlopen",side_effect=OSError):
            live,fallback,status=u.router_catalog(False)
        self.assertEqual(status,"unavailable")
        self.assertEqual(u.provider_price("opencode","openrouter","google/gemini-4-neon",u.Tokens(fresh=1_000_000),u.RATES,live,fallback),(3,"OpenRouter snapshot"))

    def test_what_if_catalog_and_aliases(self):
        snapshot=u.load_snapshot()
        providers={m.split("/",1)[0] for m in snapshot}
        for prefix in ("openai/","anthropic/","google/"):
            self.assertGreaterEqual(sum(m.startswith(prefix) for m in snapshot),3)
        self.assertIn("openai/gpt-6.2-sol",snapshot)
        self.assertIn("anthropic/claude-opus-5.5",snapshot)
        self.assertIn("google/gemini-4-neon",snapshot)
        names=u.resolve_what_if(["gpt-6.2-sol,claude-opus-5.5,gemini-4-neon"],snapshot)
        self.assertEqual(names,["openai/gpt-6.2-sol","anthropic/claude-opus-5.5","google/gemini-4-neon"])
        with self.assertRaises(ValueError):
            u.resolve_what_if(["definitely-not-a-model"],snapshot)

    def test_what_if_matches_openai_legacy_rate(self):
        snapshot=u.load_snapshot()
        pricing=u.normalize_what_if_pricing(snapshot["openai/gpt-6.2-sol"])
        for t in (u.Tokens(fresh=1000,read=500,write=200,output=100,reasoning=30),
                  u.Tokens(fresh=300000,read=10000,write=1000,output=10000,reasoning=100)):
            self.assertAlmostEqual(u.router_price(t,pricing),u.dollars(t,"gpt-6.2-sol",u.RATES),places=12)

    def test_what_if_claude_one_hour_write_and_haiku_long_context(self):
        snapshot=u.load_snapshot()
        opus=u.normalize_what_if_pricing(snapshot["anthropic/claude-opus-5.5"])
        self.assertAlmostEqual(u.router_price(u.Tokens(write=1_000_000,cache_write_hour=1_000_000),opus),8.0)
        self.assertAlmostEqual(u.router_price(u.Tokens(write=1_000_000),opus),5.0)
        haiku=u.normalize_what_if_pricing(snapshot["anthropic/claude-haiku-5.5"])
        self.assertAlmostEqual(u.router_price(u.Tokens(fresh=100_000),haiku),0.01)
        self.assertAlmostEqual(u.router_price(u.Tokens(fresh=100_001),haiku),100_001*0.5e-6)

    def test_what_if_missing_cache_write_uses_input_rate(self):
        snapshot=u.load_snapshot()
        neon=u.normalize_what_if_pricing(snapshot["google/gemini-4-neon"])
        self.assertAlmostEqual(u.router_price(u.Tokens(fresh=1_000_000,write=1_000_000),neon),6.0)

    def test_summarize_multiple_what_if_models(self):
        d=u.Data("opencode")
        u.read_oc_row(d,"s",100,json.dumps({"model":{"id":"gpt-6.2-sol","providerID":"openai"},"tokens":{"input":1_000_000,"output":100_000}}))
        x=u.summarize(d,u.RATES,["openai/gpt-6.2-sol","anthropic/claude-sonnet-5.5"],None,None)
        self.assertEqual(set(x["what_if_usd"]),{"openai/gpt-6.2-sol","anthropic/claude-sonnet-5.5"})
        self.assertEqual(x["reference_usd"],x["what_if_usd"]["openai/gpt-6.2-sol"])
        self.assertNotEqual(x["what_if_usd"]["openai/gpt-6.2-sol"],x["what_if_usd"]["anthropic/claude-sonnet-5.5"])

    def test_run_multi_what_if_json_and_list(self):
        home=self.root/"codex"
        p={"input_tokens":1000,"cached_input_tokens":100,"output_tokens":100,"reasoning_output_tokens":10}
        def ev(t,**p):return {"type":t,"timestamp":"2026-12-01T00:00:00Z","payload":p}
        lines(home/"sessions/log.jsonl",ev("session_meta",id="s"),
              ev("turn_context",turn_id="1",model="gpt-6.2-sol"),
              ev("token_usage_record",turn_id="1",response_id="r",usage=p))
        out=io.StringIO()
        with redirect_stdout(out):
            rc=u.run(["codex","--codex-home",str(home),"--offline","--what-if","gpt-6.2-sol,claude-sonnet-5.5","--json"])
        self.assertEqual(rc,0)
        payload=json.loads(out.getvalue())
        self.assertEqual(payload["reference_models"],["openai/gpt-6.2-sol","anthropic/claude-sonnet-5.5"])
        report=payload["reports"]["codex"]
        self.assertEqual(report["reference_usd"],report["what_if_usd"]["openai/gpt-6.2-sol"])
        self.assertGreater(report["what_if_usd"]["anthropic/claude-sonnet-5.5"],0)
        listing=io.StringIO()
        with redirect_stdout(listing):
            rc=u.run(["--list-what-if","claude-opus-5.5","--offline"])
        self.assertEqual(rc,0)
        self.assertIn("anthropic/claude-opus-5.5",listing.getvalue())

if __name__=="__main__":
    unittest.main()

