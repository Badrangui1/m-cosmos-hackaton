"""Нэгдсэн платформын шинэ хэсгүүдийн тест — PostgreSQL шаардахгүй.

    python -m unittest tests.test_platform -v
"""
import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import anthropic
import httpx
from fastapi.testclient import TestClient

# Тест гэрийн хавтсанд жинхэнэ түлхүүрийн файл үүсгэхгүй (тест бүр өөрийн түр файлыг заана)
os.environ.setdefault("CLAUDE_KEY_FILE", os.path.join(tempfile.gettempdir(), "procurement_platform_test", "claude.env"))

from app import auth, claude, config, dashboards, roles, sc
from app.main import app
from app.tender import router as tender

H = {"X-Requested-With": "shha"}
KEY = "sk-ant-api03-" + "A" * 40 + "wXyZ"
USR = "sk-ant-usr-" + "U" * 40 + "kLmN"            # хэрэглэгчийн sk-ant-usr- түлхүүрийн хэлбэр
WS = "wrkspc_01AbCdEfGhJkLmNpQrStUvWx"


def api_error(cls, status, message="алдаа"):
    req = httpx.Request("GET", "https://api.anthropic.com/v1/models")
    return cls(message, response=httpx.Response(status, request=req), body=None)


class KeyFile:
    """config.CLAUDE_KEY_FILE-г түр файл руу заана; text=None бол файл алга."""
    def __init__(self, text=None):
        self.text = text

    def __enter__(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "claude.env"
        if self.text is not None:
            self.path.write_text(self.text, encoding="utf-8")
        self.patch = mock.patch.object(config, "CLAUDE_KEY_FILE", self.path)
        self.patch.start()
        return self.path

    def __exit__(self, *a):
        self.patch.stop()
        self.dir.cleanup()


def user(uid=1, role_list=(), dept=1):
    return {"id": uid, "username": f"u{uid}", "full_name": f"Хэрэглэгч {uid}", "manager_id": None,
            "department_id": dept, "department": "Оффис менежмент", "roles": list(role_list)}


class Client:
    """Нэвтэрсэн хэрэглэгчийг дуурайна (auth.current_user-г солино)."""
    def __init__(self, u):
        self.u = u

    def __enter__(self):
        app.dependency_overrides[auth.current_user] = lambda: self.u
        self.c = TestClient(app)
        return self.c

    def __exit__(self, *a):
        app.dependency_overrides.clear()


class Roles(unittest.TestCase):
    def test_menu_by_role(self):
        keys = lambda u: [d["key"] for d in roles.menu(u)["dashboards"]]
        self.assertEqual(keys(user()), ["direct"])
        self.assertEqual(keys(user(role_list=["proc"])), ["direct", "sc"])
        self.assertEqual(keys(user(role_list=["admin"])), ["admin", "direct", "sc"])
        pages = lambda u: [w["key"] for w in roles.menu(u)["workspaces"]]
        self.assertEqual(pages(user(role_list=["admin"])), ["home", "direct", "special", "comparison"])
        for other in ([], ["proc"], ["fin"], ["approver"], ["proc", "fin", "approver"]):      # харьцуулалт зөвхөн админд
            self.assertEqual(pages(user(role_list=other)), ["home", "direct", "special"])

    def test_matrix_rows_have_all_columns(self):
        self.assertTrue(all(len(r) == 7 for r in roles.MATRIX))


class Access(unittest.TestCase):
    def test_requester_cannot_reach_admin_or_tender_or_sc_dashboard(self):
        with Client(user()) as c:
            self.assertEqual(c.get("/api/tender/jobs").status_code, 403)
            self.assertEqual(c.get("/api/dash/sc").status_code, 403)
            self.assertEqual(c.get("/api/sc/history").status_code, 403)
            self.assertEqual(c.put("/api/admin/users/2/roles", json={"roles": []},
                                   headers={"X-Requested-With": "shha"}).status_code, 403)

    def test_not_logged_in(self):
        c = TestClient(app)
        self.assertEqual(c.get("/api/dash/sc").status_code, 401)
        self.assertEqual(c.get("/api/tender/jobs").status_code, 401)

    def test_csrf_header_required(self):
        with Client(user(role_list=["admin"])) as c:
            self.assertEqual(c.post("/api/sc/cases").status_code, 403)

    def test_admin_sees_saved_tender_jobs(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(config, "DATA_DIR", Path(d)):
            job = {"status": "done", "created_at": "2026-12-18T10:00:00", "created_by": "Админ", "requirements": "Сервер",
                   "companies": [{"name": "А ХХК", "status": "done", "documents": {"a.pdf": "текст"},
                                  "result": {"overall_score": 80, "requirements": [], "critical_issues": []}}]}
            tender.save("0" * 8 + "-0000-0000-0000-" + "0" * 12, job)
            saved = json.loads(next((Path(d) / "tender").glob("*.json")).read_text(encoding="utf-8"))
            self.assertEqual(saved["companies"][0]["documents"], ["a.pdf"])   # баримтын текст хадгалагдахгүй
            with Client(user(role_list=["admin"])) as c:
                r = c.get("/api/tender/jobs")
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.json()[0]["companies"][0]["name"], "А ХХК")
                self.assertEqual(c.get("/api/tender/export/../../etc").status_code, 404)


class TenderAnalyzer(unittest.TestCase):
    def test_reads_the_text_block_after_thinking(self):
        """Шинэ загвар thinking блокоор эхэлдэг: content[0] биш, эхний text блокийг уншина (API түлхүүргүй)."""
        from types import SimpleNamespace as NS
        from app.tender import analyzer
        reply = NS(content=[NS(type="thinking", thinking=""),
                            NS(type="text", text='```json\n{"overall_score": 81, "requirements": []}\n```')])
        fake = NS(messages=NS(create=lambda **kw: reply))
        with mock.patch.object(analyzer, "get_client", return_value=fake):
            out = analyzer.analyze("UPS 40kVA", "Пауэр Систем ХХК", {"санал.pdf": "Үнийн санал"})
        self.assertEqual(out["overall_score"], 81)


class TenderStats(unittest.TestCase):
    def test_winner_scores_and_errors(self):
        jobs = [{"id": "x", "status": "done", "created_at": "2026-12-18", "requirements": "Принтер\nбусад",
                 "companies": [
                     {"name": "А", "result": {"overall_score": 82, "price_total": 1000,
                                             "requirements": [{"status": "fully_met"}, {"status": "not_met"}],
                                             "critical_issues": ["даатгал алга"]}},
                     {"name": "Б", "result": {"overall_score": 60, "requirements": [{"status": "partially_met"}]}},
                     {"name": "В", "result": {"overall_score": 0, "_error": True}}]}]
        s = dashboards.tender_stats(jobs)
        self.assertEqual(s["kpi"], {"analyses": 1, "suppliers": 3, "avg_score": 71.0, "critical": 1, "errors": 1})
        self.assertEqual(s["jobs"][0]["winner"], "А")
        self.assertEqual(s["req_status"], {"fully_met": 1, "partially_met": 1, "not_met": 1})
        self.assertEqual(s["board"][0], {"name": "А", "evaluated": 1, "avg": 82.0, "wins": 1})
        self.assertEqual(s["jobs"][0]["requirements"], "Принтер")

    def test_empty(self):
        self.assertIsNone(dashboards.tender_stats([])["latest"])


class Helpers(unittest.TestCase):
    def test_alert_key_groups(self):
        self.assertEqual(dashboards._alert_key("Үнэ өмнөхөөс их өндөр: Цаас"), "Үнэ өмнөхөөс их өндөр")
        self.assertEqual(dashboards._alert_key("Дүн 5,000,000.00 ₮-өөс хэтэрсэн (6,000,000.00 ₮)"), "Дүн 5,000,000.00 ₮-өөс хэтэрсэн")

    def test_band(self):
        self.assertEqual(dashboards.band(47_252_236), "20–50 сая")
        self.assertEqual(dashboards.band(155_040_000), "100–300 сая")
        self.assertEqual(dashboards.band(2e9), "> 1 тэрбум (ТУЗ)")


class CosmosDashboard(unittest.TestCase):
    """COSMOS (2).zip-ийн жинхэнэ out/history, out/archive өгөгдөл дээр."""
    def test_sc_dashboard_real_data(self):
        with Client(user(role_list=["proc"])) as c:
            r = c.get("/api/dash/sc")
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        self.assertEqual(d["kpi"]["cases"], 9)
        self.assertEqual(d["kpi"]["approved"], 4)
        self.assertEqual(d["kpi"]["archived"], 4)
        self.assertAlmostEqual(d["kpi"]["approved_amount"], 47252236 + 155040000 + 13720000 + 25575000)
        self.assertEqual({s["key"]: s["value"] for s in d["status"]}, {"approved": 4, "returned": 2, "switched": 2, "blocked": 1})
        self.assertEqual(d["kpi"]["tampered"], 0)

    def test_reason_for_blocked_and_returned(self):
        self.assertEqual(dashboards._reason({"status": "blocked", "blockers": ["Үнийн саналын тооцоо буруу"]}),
                         "Үнийн саналын тооцоо буруу")
        self.assertEqual(dashboards._reason({"status": "returned", "returned_by": {"comment": "Баримт дутуу"},
                                             "blockers": ["x"]}), "Баримт дутуу")
        self.assertIsNone(dashboards._reason({"status": "approved", "blockers": ["x"]}))

    def test_archive_files_only_for_reviewers(self):
        a = next(x for x in sc.cosmos().archive_items({}) if x["files"])
        path = a["files"][0]["path"]
        with Client(user(9)) as c:     # нэгжтэй ажилтан, эрхгүй
            self.assertEqual(c.get("/api/sc/file", params={"path": path}).status_code, 403)
        with Client(user(9, ["fin"])) as c:
            self.assertEqual(c.get("/api/sc/file", params={"path": path}).status_code, 200)
        with Client(user(9, ["fin"])) as c:   # out/-оос гадагш гарахгүй
            self.assertEqual(c.get("/api/sc/file", params={"path": "../server.py"}).status_code, 404)

    def test_config_works_as_first_cosmos_call(self):
        import sys
        saved = sc._mod
        mods = {k: v for k, v in sys.modules.items() if k == "cosmos_sc" or k.startswith("cosmos_sc.")}
        here = str(config.COSMOS_DIR)
        try:
            sc._mod = None
            for k in mods:
                del sys.modules[k]
            while here in sys.path:
                sys.path.remove(here)
            with Client(user()) as c:
                r = c.get("/api/sc/config")
            self.assertEqual(r.status_code, 200, r.text)
            self.assertIn("Оффис менежмент", r.json()["units"])
        finally:
            sc._mod = saved or sc._mod

    def test_fin_and_approver_can_open(self):
        for r in ("fin", "approver", "admin"):
            with Client(user(role_list=[r])) as c:
                self.assertEqual(c.get("/api/dash/sc").status_code, 200, r)


class CosmosCheckpoints(unittest.TestCase):
    """Хэн аль шалгах цэгийг шийдэх вэ — үүргийн хуваарилалт."""
    def session(self, kind, title, role=""):
        c = sc.cosmos()
        s = c.Session()
        ev = {"type": "checkpoint", "kind": kind, "id": "cp1", "title": title, "role": role}
        s.events.append(ev)
        s.pending = {"id": "cp1", "allowed": ["1", "4"], "note_required": ()}
        sc.META["r1"] = {"starter": 1, "cp2_by": 2, "answers": []}
        return s

    def test_checkpoint1_only_starter(self):
        s = self.session("checkpoint", "ШАЛГАХ ЦЭГ 1 — Бэлтгэсэн ажилтан")
        self.assertTrue(sc._may_answer("r1", s, user(1))[0])
        self.assertFalse(sc._may_answer("r1", s, user(5, ["proc"]))[0])

    def test_checkpoint2_proc_not_starter(self):
        s = self.session("checkpoint", "ШАЛГАХ ЦЭГ 2 — ХА мэргэжилтэн")
        self.assertTrue(sc._may_answer("r1", s, user(5, ["proc"]))[0])
        self.assertFalse(sc._may_answer("r1", s, user(1, ["proc"]))[0])   # өөрийн хэрэг
        self.assertFalse(sc._may_answer("r1", s, user(6, ["admin"]))[0])

    def test_approval_roles_and_conflicts(self):
        s = self.session("approval", "Цахим батлалт 1/3", "Санхүүгийн удирдлагын хэлтсийн захирал / санхүүгийн шинжээч")
        self.assertTrue(sc._may_answer("r1", s, user(7, ["fin"]))[0])
        self.assertFalse(sc._may_answer("r1", s, user(8, ["approver"]))[0])
        s = self.session("approval", "Цахим батлалт 2/3", "Газрын удирдлага")
        self.assertTrue(sc._may_answer("r1", s, user(8, ["approver"]))[0])
        self.assertFalse(sc._may_answer("r1", s, user(2, ["approver"]))[0])   # ЦЭГ 2-ыг шийдсэн хүн
        self.assertFalse(sc._may_answer("r1", s, user(6, ["admin"]))[0])

    def test_cfo_row_is_an_executive_approval_not_finance_analyst(self):
        s = self.session("approval", "Цахим батлалт 1/5", "Санхүү хариуцсан захирал")
        self.assertTrue(sc._may_answer("r1", s, user(8, ["approver"]))[0])
        self.assertFalse(sc._may_answer("r1", s, user(7, ["fin"]))[0])

    def tearDown(self):
        sc.META.pop("r1", None)


class LocalStart(unittest.TestCase):
    """start.bat → app.local (нэг товшилтоор асаах)."""

    def test_import_creates_nothing(self):
        import importlib
        from app import local
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "home"
            with mock.patch.dict(os.environ, {"PLATFORM_HOME": str(home), "PLATFORM_PORT": "8123"}):
                local = importlib.reload(local)
                self.assertEqual((local.HOME, local.URL), (home, "http://127.0.0.1:8123"))
                self.assertFalse(home.exists())
        importlib.reload(local)

    def test_start_bat_is_plain_crlf(self):
        raw = (Path(__file__).resolve().parent.parent / "start.bat").read_bytes()
        self.assertTrue(raw.isascii())
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))    # cmd.exe: LF-only мөрөнд goto шошго алдагдаж болно


class ClaudeKey(unittest.TestCase):
    """Claude API-ийн ганц түлхүүр нэг файлд; Харьцуулалт → Тохиргоо тэр файлыг засна (app/claude.py)."""

    def test_only_admin_can_see_or_change_it(self):
        for r in ([], ["proc"], ["fin"], ["approver"], ["proc", "fin", "approver"]):
            with Client(user(role_list=r)) as c:
                self.assertEqual(c.get("/api/admin/claude").status_code, 403, r)
                self.assertEqual(c.put("/api/admin/claude", json={"api_key": KEY}, headers=H).status_code, 403, r)
                self.assertEqual(c.delete("/api/admin/claude", headers=H).status_code, 403, r)
                self.assertEqual(c.post("/api/admin/claude/verify", headers=H).status_code, 403, r)

    def test_rejects_what_is_not_an_api_key(self):
        bad = ["", "abc", "sk-ant-api03-short", "sk-ant-api03-" + "a" * 20 + " " + "b" * 20,
               "sk-ant-api03-" + "ж" * 30, "sk-ant-admin01-" + "a" * 40, "sk-ant-oat01-" + "a" * 40]
        with KeyFile() as path, Client(user(role_list=["admin"])) as c:
            for k in bad:
                r = c.put("/api/admin/claude", json={"api_key": k}, headers=H)
                self.assertEqual(r.status_code, 400, k)
                self.assertNotIn("a" * 20, r.text)            # түлхүүрийг хариунд буцааж бичихгүй
            r = c.put("/api/admin/claude", json={"api_key": KEY, "workspace_id": "default"}, headers=H)
            self.assertEqual(r.status_code, 400)
            self.assertFalse(path.exists())                   # татгалзсан бол файлд юу ч бичихгүй
        self.assertEqual(claude.check_format("  " + KEY + "\n"), KEY)
        self.assertEqual(claude.check_format(USR), USR)       # хувийн түлхүүрийг хүлээж авна

    def test_hint_shows_only_the_ends(self):
        self.assertEqual(claude.hint(KEY), "sk-ant-…wXyZ")
        self.assertEqual(claude.hint("abc"), "…")

    def test_the_file_is_the_one_place(self):
        env = {"ANTHROPIC_API_KEY": "sk-ant-api03-" + "E" * 40}
        with KeyFile() as path, mock.patch.dict(os.environ, env):
            with self.assertRaises(claude.NotConfigured):
                claude.client()                               # орчны хувьсагчийг ашиглахгүй
            claude.ensure_file()                              # хоосон загвар үүснэ
            self.assertIn("ANTHROPIC_API_KEY=\n", path.read_text(encoding="utf-8"))
            self.assertFalse(claude.configured())
        text = ("\ufeff# гараар бичсэн файл\n"
                f'export ANTHROPIC_API_KEY="{USR}"   # хувийн түлхүүр\n'
                f"ANTHROPIC_WORKSPACE_ID = {WS}\n")
        with KeyFile(text) as path:
            self.assertEqual(claude.read(), {"key": USR, "workspace": WS, "error": ""})
            c = claude.client()
            self.assertEqual((c.api_key, c.default_headers["anthropic-workspace-id"]), (USR, WS))
            claude.ensure_file()                              # байгаа файлыг дарж бичихгүй
            self.assertEqual(path.read_text(encoding="utf-8"), text)
            claude.write(KEY, "")                             # вэбээс хадгалах = мөн энэ файл
            self.assertEqual(claude.read(), {"key": KEY, "workspace": "", "error": ""})
            self.assertEqual([p.name for p in path.parent.iterdir()], ["claude.env"])   # түр файл үлдээгүй
            c = claude.client()                               # солигдсон түлхүүр шууд хэрэгжинэ
            self.assertEqual(c.api_key, KEY)
            self.assertNotIn("anthropic-workspace-id", c.default_headers)
        with KeyFile("ANTHROPIC_API_KEY= # хоосон\n"):
            self.assertFalse(claude.configured())

    def test_file_edited_by_hand(self):
        """Notepad-аар засахад гардаг хэлбэрүүд."""
        for text, enc in ((f"{USR}\n", "utf-8"),                                    # түлхүүрийг ганцаар нь буулгасан
                          (f"ANTHROPIC_API_KEY=\n{USR}\n", "utf-8"),                # «=»-ийн ард биш, дараагийн мөрөнд
                          (claude.TEMPLATE.format(key="", workspace="") + USR, "utf-8"),   # файлын төгсгөлд
                          (claude.TEMPLATE.format(key="", workspace=USR), "utf-8"),        # Workspace ID-ийн мөрөнд
                          (f"# тайлбар\r\nANTHROPIC_API_KEY={USR}\r\n", "utf-16"),  # Notepad «Unicode»
                          (f"# тайлбар\nANTHROPIC_API_KEY={USR}\n", "cp1251")):      # ANSI
            with KeyFile() as path:
                path.write_bytes(text.encode(enc))
                self.assertEqual((claude.key(), claude.read()["workspace"]), (USR, ""), enc)

    def test_tender_will_not_start_without_a_key(self):
        with KeyFile(), Client(user(role_list=["admin"])) as c:
            r = c.post("/api/tender/analyze", headers=H, data={"requirements": "UPS", "company_names": ["А ХХК"]},
                       files=[("zip_files", ("a.zip", b"PK\x05\x06" + b"\0" * 18, "application/zip"))])
        self.assertEqual(r.status_code, 400)
        self.assertIn("Тохиргоо", r.json()["detail"])

    def test_running_analysis_says_where_to_set_the_key(self):
        job_id = "1" * 8 + "-0000-0000-0000-" + "1" * 12
        tender.jobs[job_id] = {"status": "running", "requirements": "UPS", "req_weights": [], "progress": 0, "total": 1,
                               "created_at": "2026-12-18T10:00:00", "created_by": "Админ",
                               "companies": [{"name": "А ХХК", "documents": {"a.pdf": "текст"}, "status": "pending"}]}
        try:
            with tempfile.TemporaryDirectory() as d, mock.patch.object(config, "DATA_DIR", Path(d)), KeyFile():
                asyncio.run(tender._run_analysis(job_id))
            self.assertEqual(tender.jobs[job_id]["companies"][0]["result"]["summary"], claude.MISSING)
        finally:
            tender.jobs.pop(job_id, None)

    def test_verify_checks_each_model(self):
        def retrieve(model):
            if model == config.TENDER_MODEL:
                return NS(id=model)
            raise api_error(anthropic.NotFoundError, 404)
        fake = NS(with_options=lambda **kw: NS(models=NS(retrieve=retrieve)))
        with mock.patch.object(claude, "client", return_value=fake), Client(user(role_list=["admin"])) as c:
            r = c.post("/api/admin/claude/verify", headers=H).json()
        self.assertFalse(r["ok"])
        self.assertEqual([m["ok"] for m in r["models"]], [True, False])   # тендер ✓, COSMOS-ийн загвар ✗

        def denied(model):
            raise api_error(anthropic.AuthenticationError, 401)
        fake = NS(with_options=lambda **kw: NS(models=NS(retrieve=denied)))
        with mock.patch.object(claude, "client", return_value=fake), Client(user(role_list=["admin"])) as c:
            r = c.post("/api/admin/claude/verify", headers=H).json()
        self.assertEqual((r["ok"], "401" in r["detail"]), (False, True))
        with KeyFile(), Client(user(role_list=["admin"])) as c:
            r = c.post("/api/admin/claude/verify", headers=H).json()
        self.assertEqual((r["ok"], r["detail"]), (False, claude.MISSING))

    def test_verify_explains_workspace_errors(self):
        """Байгууллагын түвшний (organization-scoped) түлхүүр: Workspace ID дутуу эсвэл буруу."""
        no_scope = ("This API key is not scoped to a workspace, so this request must include the "
                    "anthropic-workspace-id header with the ID of the workspace to use.")
        cases = [("", anthropic.BadRequestError, 400, no_scope, claude.NO_WORKSPACE),
                 (WS, anthropic.BadRequestError, 400, "anthropic-workspace-id header must be a valid workspace ID.",
                  claude.BAD_WORKSPACE),
                 (WS, anthropic.NotFoundError, 404, "Workspace `5f2c` not found.", claude.BAD_WORKSPACE)]
        for ws, cls, code, message, expected in cases:
            def retrieve(model, cls=cls, code=code, message=message):
                raise api_error(cls, code, message)
            fake = NS(with_options=lambda **kw: NS(models=NS(retrieve=retrieve)))
            with KeyFile(f"ANTHROPIC_API_KEY={USR}\nANTHROPIC_WORKSPACE_ID={ws}\n"), \
                    mock.patch.object(claude, "client", return_value=fake), Client(user(role_list=["admin"])) as c:
                r = c.post("/api/admin/claude/verify", headers=H).json()
            self.assertEqual((r["ok"], r["detail"]), (False, expected), message)


class CosmosAI(unittest.TestCase):
    """COSMOS-ийн AI шалгалт платформын ганц түлхүүрийг ашиглана; Claude Code CLI-г хэзээ ч дуудахгүй."""

    def setUp(self):
        sc.cosmos()
        from cosmos_sc import ai_review
        self.ai = ai_review
        self.queue = tempfile.TemporaryDirectory()
        self.patches = [mock.patch.object(ai_review, "QUEUE_DIR", self.queue.name),
                        mock.patch.dict(os.environ, {"COSMOS_AI": "1"}),
                        mock.patch("subprocess.run", side_effect=AssertionError("Claude Code CLI дуудагдлаа"))]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.queue.cleanup()

    def test_no_key_skips_ai_and_queues_nothing(self):
        with mock.patch.object(claude, "key", return_value=None):
            with self.assertRaises(self.ai.AIUnavailable) as e:
                self.ai.ask_model("system", "prompt")
        self.assertEqual(str(e.exception), claude.MISSING)
        self.assertEqual(os.listdir(self.queue.name), [])

    def test_with_key_asks_through_the_platform_client(self):
        seen = {}

        def create(**kw):
            seen.update(kw)
            return NS(stop_reason="end_turn", model=kw["model"], usage=NS(input_tokens=10, output_tokens=5),
                      content=[NS(type="thinking", thinking=""), NS(type="text", text='{"answers": [{"id": "q1"}]}')])
        fake = NS(beta=NS(messages=NS(create=create)))
        with mock.patch.object(claude, "key", return_value=KEY), mock.patch.object(claude, "client", return_value=fake):
            answers, usage = self.ai.ask_model("system", "prompt")
        self.assertEqual(answers, [{"id": "q1"}])
        self.assertEqual(seen["model"], self.ai.MODEL)

    def test_bad_key_points_to_the_settings_page(self):
        def create(**kw):
            raise api_error(anthropic.AuthenticationError, 401)
        fake = NS(beta=NS(messages=NS(create=create)))
        with mock.patch.object(claude, "key", return_value=KEY), mock.patch.object(claude, "client", return_value=fake):
            with self.assertRaises(self.ai.AIUnavailable) as e:
                self.ai.ask_model("system", "prompt")
        self.assertIn("Харьцуулалт → Тохиргоо", str(e.exception))
        self.assertNotIn("ANTHROPIC_API_KEY", str(e.exception))


class Pages(unittest.TestCase):
    def test_dashboards_are_named_after_the_types(self):
        for key, page in (("direct", "Шууд худалдан авалт"), ("special", "Тусгай нөхцөл"), ("comparison", "Харьцуулалт")):
            dash = {"special": "sc", "comparison": "admin"}.get(key, key)
            self.assertEqual(roles.WORKSPACES[key]["title"], page)
            self.assertEqual(roles.DASHBOARDS[dash]["title"], page)
            self.assertIn(f"<h2>{page}</h2>", TestClient(app).get(roles.DASHBOARDS[dash]["path"]).text)

    def test_stale_browser_page_is_cleared(self):
        c = TestClient(app)
        self.assertEqual(c.get("/api/portal/me").headers.get("clear-site-data"), '"cache"')     # хуучин portal.js
        self.assertNotIn("clear-site-data", c.get("/api/portal/me?v=4").headers)
        for f in ("/portal.js", "/dash/common.js"):
            self.assertIn("/api/portal/me?v=", c.get(f).text)

    def test_pages_and_csp(self):
        c = TestClient(app)
        for path in ("/dash/admin.html", "/dash/direct.html", "/dash/sc.html", "/direct/", "/portal.js", "/dash/common.js"):
            r = c.get(path)
            self.assertEqual(r.status_code, 200, path)
            self.assertNotIn("unsafe-inline", r.headers["content-security-policy"], path)
        for path in ("/tender/", "/sc/"):
            r = c.get(path)
            self.assertEqual(r.status_code, 200, path)
            self.assertIn("unsafe-inline", r.headers["content-security-policy"], path)
        self.assertIn("/api/sc/runs/current", c.get("/sc/").text)
        tender_page = c.get("/tender/").text
        self.assertIn("/api/tender/analyze", tender_page)
        self.assertIn("/dash/dash.css", tender_page)               # бүх хуудас нэг загвар
        r = c.get("/direct/", follow_redirects=False)              # хуучин холбоос нэгдсэн хуудас руу
        self.assertEqual((r.status_code, r.headers["location"]), (307, "/"))


if __name__ == "__main__":
    unittest.main()
