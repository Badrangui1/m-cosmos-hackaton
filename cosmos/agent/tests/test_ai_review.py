"""The hybrid run: rules first, AI only for what the rules left open, rules decide again.

No network: the model call is replaced by a fake that returns fixed answers.
"""
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cosmos_sc import agent, ai_review, inputs, rules  # noqa: E402
from cosmos_sc.agent import find_case_files  # noqa: E402

TODAY = date(2026, 12, 14)
MOCK_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                        "mock_cases", "Тусгай нөхцөл")
CASE02 = os.path.join(MOCK_DIR, "02_firewall_nonexclusive_advance_xlsx")
CASE04 = os.path.join(MOCK_DIR, "04_toner_name_mismatch_master_contract")
OTHERS = "Products may also be supplied in the Territory by other authorised resellers."


def load(case):
    task, quotes, evid = find_case_files(case)
    req, quote = inputs.get_request(task), inputs.read_quote(quotes[0])
    ev = [inputs.read_evidence(p) for p in evid]
    return req, quote, ev, rules.classify_condition(req, quote, ev, TODAY)


def fake(answer_for):
    """A model call that answers each question with answer_for(question_id, prompt)."""
    calls = []

    def call(system, prompt):
        calls.append(prompt)
        ids = [line.split(":")[0] for line in prompt.split("Questions:\n")[1].splitlines()]
        return [answer_for(i, prompt) for i in ids], {"input_tokens": 1, "output_tokens": 1}
    call.calls = calls
    return call


def ans(i, verdict, quote="", line=0, note=""):
    return {"id": i, "verdict": verdict, "line": line, "quote": quote, "note": note}


@unittest.skipUnless(os.path.isdir(MOCK_DIR), "mock cases not generated")
class Select(unittest.TestCase):
    def test_case02_sends_only_open_reading_questions(self):
        req, quote, ev, cond = load(CASE02)
        qs = ai_review.select_questions(req, quote, ev, cond)
        # "is the extra FortiAnalyzer line wanted" is the unit's call: not sent.
        # "is it in the letter's schedule" (rules: only likely) and exclusivity are.
        self.assertEqual([q.kind for q in qs], ["schedule", "exclusivity"])
        prompt, docs = ai_review.build_prompt(qs, req, quote, ev)
        self.assertEqual(sorted(docs), ["E1", "Q"])
        self.assertIn(OTHERS, " ".join(prompt.split()))

    def test_name_mismatch_is_asked(self):
        req, quote, ev, cond = load(CASE04)
        kinds = [q.kind for q in ai_review.select_questions(req, quote, ev, cond)]
        self.assertIn("same_company", kinds)


@unittest.skipUnless(os.path.isdir(MOCK_DIR), "mock cases not generated")
class Merge(unittest.TestCase):
    def test_ai_finds_other_resellers_keeps_medium_and_adds_note(self):
        req, quote, ev, cond = load(CASE02)
        r = ai_review.review(req, quote, ev, cond, call=fake(lambda i, p: ans(i, "no", OTHERS)))
        self.assertEqual(r.changes, [])
        self.assertTrue(any("бусад эрх бүхий борлуулагч" in n for n in r.notes))
        self.assertEqual(rules.classify_condition(req, quote, ev, TODAY).confidence, "medium")

    def test_made_up_quote_is_rejected(self):
        req, quote, ev, cond = load(CASE02)
        r = ai_review.review(req, quote, ev, cond,
                             call=fake(lambda i, p: ans(i, "yes", "NETSOL LLC is the exclusive distributor")))
        self.assertEqual(r.changes, [])
        self.assertFalse(ev[0].exclusive)
        self.assertTrue(any("ишлэл" in n for n in r.notes))

    def test_verified_yes_feeds_the_rules(self):
        req, quote, ev, cond = load(CASE02)
        quoted = "NETSOL LLC (“Reseller”) is currently one of our authorised resellers"
        r = ai_review.review(req, quote, ev, cond, call=fake(lambda i, p: ans(i, "yes", quoted)))
        self.assertEqual(len(r.changes), 1)
        self.assertTrue(ev[0].exclusive)
        self.assertEqual(rules.classify_condition(req, quote, ev, TODAY).confidence, "high")

    def test_same_company_yes_adds_alias(self):
        req, quote, ev, cond = load(CASE04)
        name = ev[0].beneficiary
        r = ai_review.review(req, quote, ev, cond,
                             call=fake(lambda i, p: ans(i, "yes" if name in p else "unclear")))
        self.assertIn(name, quote.supplier_aliases)
        self.assertTrue(rules._same_company(name, quote))
        self.assertTrue(r.changes)


@unittest.skipUnless(os.path.isdir(MOCK_DIR), "mock cases not generated")
class AgentRun(unittest.TestCase):
    def run_case(self, case, call, ai="1"):
        old_call, old_env = agent.ai_review_call, os.environ.get("COSMOS_AI")
        agent.ai_review_call = call
        os.environ["COSMOS_AI"] = ai
        try:
            with tempfile.TemporaryDirectory() as out, redirect_stdout(io.StringIO()):
                return agent.run_agent(case, out, TODAY, auto_approve=True)
        finally:
            agent.ai_review_call = old_call
            if old_env is None:
                os.environ.pop("COSMOS_AI", None)
            else:
                os.environ["COSMOS_AI"] = old_env

    def test_case02_hybrid_run(self):
        call = fake(lambda i, p: ans(i, "no", OTHERS))
        result = self.run_case(CASE02, call)
        tools = [s["tool"] for s in result["steps"]]
        self.assertEqual(len(call.calls), 1)                       # one request for the whole case
        for t in ("ai_review", "ai_merge", "proof_gate"):
            self.assertIn(t, tools)
        self.assertEqual(result["summary"]["confidence"], "medium")
        # medium = the specialist must write a judgement; an automatic run never invents one
        self.assertFalse(result["summary"]["approved"])
        self.assertNotIn("route_approval", tools)

    def test_without_ai_the_rules_result_stands(self):
        def broken(system, prompt):
            raise ai_review.AIUnavailable("no key")
        result = self.run_case(CASE02, broken)
        step = next(s for s in result["steps"] if s["tool"] == "ai_review")
        self.assertEqual(step["severity"], "ask")
        self.assertIn("алгассан", step["output_summary"])
        self.assertEqual(result["summary"]["confidence"], "medium")


class Queue(unittest.TestCase):
    """No API and no signed-in CLI: the question is queued; a reviewer's answer file is used next time."""

    def test_queue_round_trip(self):
        from unittest import mock
        import json

        def down(*a):
            raise ai_review.AIUnavailable("down")
        with tempfile.TemporaryDirectory() as q, \
                mock.patch.object(ai_review, "QUEUE_DIR", q), \
                mock.patch.object(ai_review, "call_claude", down), \
                mock.patch.object(ai_review, "call_claude_cli", down), \
                mock.patch.dict(os.environ, {"COSMOS_AI": "1"}):
            with self.assertRaises(ai_review.AIUnavailable) as err:
                ai_review.ask_model("sys", "prompt")
            key = ai_review.queue_key("sys", "prompt")
            self.assertIn(key, str(err.exception))
            self.assertTrue(os.path.isfile(os.path.join(q, f"{key}.question.json")))
            with open(os.path.join(q, f"{key}.answer.json"), "w", encoding="utf-8-sig") as fh:
                json.dump({"by": "tester", "answers": [ans("q1", "no")]}, fh)
            answers, usage = ai_review.ask_model("sys", "prompt")
            self.assertEqual(answers[0]["verdict"], "no")
            self.assertIn("tester", usage["model"])

    def test_off_switch_wins(self):
        from unittest import mock
        with mock.patch.dict(os.environ, {"COSMOS_AI": "0"}):
            with self.assertRaises(ai_review.AIUnavailable):
                ai_review.ask_model("sys", "prompt")


if __name__ == "__main__":
    unittest.main()
