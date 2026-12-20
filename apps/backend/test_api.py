import os
import json
import secrets
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from apps.backend import accounts, agent, main


class AccountsAPI(unittest.TestCase):
    pair = {"season":2026, "drivers":["ANT","VER"]}

    def setUp(self):
        state = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, F1_STATE_DIR=state))
        self.password = secrets.token_urlsafe(18)
        self.client = self.device()

    def device(self):
        return TestClient(main.app, base_url="https://testserver", headers={"X-F1-Client":"1"})

    def register(self, client, login="Driver_1"):
        response = client.post("/api/auth/register",json=dict(
            login=login,password=self.password,confirmation=self.password))
        self.assertEqual(response.status_code,200)
        return response

    def test_password_storage_session_and_logout(self):
        client = self.client
        data = dict(login="Driver_1",password=self.password)
        for edit in ({"login":"bad name"},{"confirmation":"mismatch"},{"password":"short"},
                     {"password":"я"*37,"confirmation":"я"*37}):
            res=client.post("/api/auth/register",json=data|{"confirmation":self.password}|edit)
            self.assertEqual(res.status_code,422)
            self.assertNotIn(self.password,res.text)
        response=self.register(client)
        for attr in ("HttpOnly","Secure","Max-Age=2592000"):
            self.assertIn(attr,response.headers["set-cookie"])
        session=client.cookies.get(accounts.COOKIE)
        other=self.device()
        self.register(other,"Driver_2")
        with accounts.store() as db:
            hashes=[r[0] for r in db.execute("SELECT password_hash FROM users")]
            self.assertNotEqual(*hashes)
            self.assertTrue(accounts.bcrypt.checkpw(self.password.encode(),hashes[0]))
            dump="\n".join(db.iterdump())
            self.assertNotIn(session,dump)
            self.assertNotIn(self.password,dump)
        self.assertEqual(client.post("/api/auth/logout",json={}).status_code,200)
        self.assertIsNone(client.get("/api/auth/me").json()["login"])
        client.cookies.set(accounts.COOKIE,session)
        self.assertEqual(client.get("/api/comparisons").status_code,401)
        self.assertEqual(client.post("/api/auth/login",json=data|{"password":"wrong-password"}).status_code,401)
        login=client.post("/api/auth/login",json=data|{"remember":False,"login":"driver_1"},
                          headers={"Origin":"https://localhost"})
        self.assertEqual(login.json()["login"],"Driver_1")
        self.assertIn("SameSite=none",login.headers["set-cookie"])
        self.assertNotIn("Max-Age",login.headers["set-cookie"])
        self.assertEqual(login.headers["access-control-allow-credentials"],"true")

    def test_access_controls(self):
        for route in ("chat","compare","telemetry/analysis","ghost/analysis","rules/analysis","news/analysis",
                      "comparisons/propose","comparisons/decide"):
            self.assertEqual(self.client.post("/api/"+route,json={}).status_code,401)
        self.assertEqual(TestClient(main.app).post("/api/auth/login",json={}).status_code,403)
        self.register(self.client)
        with accounts.store() as db:
            db.execute("UPDATE sessions SET expires=0")
        self.assertEqual(self.client.get("/api/comparisons").status_code,401)

    def test_limit_applies_before_bcrypt(self):
        data=dict(login="demo",password=self.password)
        with patch("apps.backend.accounts.bcrypt.checkpw", return_value=False) as check:
            for attempt in range(10):
                self.assertEqual(self.client.post("/api/auth/login",json=data).status_code,401)
            self.assertEqual(self.client.post("/api/auth/login",json=data|dict(login="DEMO")).status_code,429)
            self.assertEqual(check.call_count,10)

    def test_owner_bound_one_time_decisions(self):
        a,b=self.client,self.device()
        self.register(a)
        self.register(b,"driver_2")
        def propose(**kwargs):
            return a.post("/api/comparisons/propose",json=self.pair|kwargs).json()["token"]
        def decide(client,token,confirm=True):
            return client.post("/api/comparisons/decide",json=dict(token=token,confirm=confirm))
        token=propose()
        self.assertEqual(decide(b,token).status_code,409)
        self.assertFalse(decide(a,token,False).json()["saved"])
        self.assertEqual(decide(a,token).status_code,409)
        self.assertEqual(a.get("/api/comparisons").json(),[])
        token=propose()
        self.assertTrue(decide(a,token).json()["saved"])
        self.assertEqual(decide(a,token).status_code,409)
        self.assertEqual(b.get("/api/comparisons").json(),[])
        target=a.get("/api/comparisons").json()[0]["id"]
        self.assertEqual(b.post("/api/comparisons/propose",json=self.pair|dict(target=target)).status_code,404)
        old=propose(target=target)
        token=propose(target=target,drivers=["ANT","RUS"])
        self.assertTrue(decide(a,token).json()["saved"])
        self.assertEqual(decide(a,old).status_code,409)
        self.assertEqual(a.get("/api/comparisons").json()[0]["drivers"],["ANT","RUS"])
        token=propose()
        with accounts.store() as db:
            db.execute("UPDATE proposals SET expires=0")
        self.assertEqual(decide(a,token).status_code,409)

    def test_saved_comparison_restores_view_and_selection(self):
        self.register(self.client)
        selection=dict(self.pair,view="strategy",round=23,laps=[36,36])
        proposal=self.client.post("/api/comparisons/propose",json=selection).json()
        self.assertEqual(proposal["after"]["view"],"strategy")
        self.assertTrue(self.client.post("/api/comparisons/decide",json=dict(
            token=proposal["token"],confirm=True)).json()["saved"])
        saved=self.client.get("/api/comparisons").json()[0]
        self.assertEqual({key:saved[key] for key in ("view","season","round","drivers","laps")},
                         dict(view="strategy",season=2026,round=23,drivers=["ANT","VER"],laps=[36,36]))
        self.assertEqual(self.client.post("/api/comparisons/propose",json=self.pair|dict(
            view="unknown")).status_code,422)

    @patch("apps.backend.main.reserve_call",return_value="test")
    @patch("apps.backend.main.httpx.post")
    def test_agent_owner_and_explicit_confirmation(self, post, reserve):
        client=self.client
        self.register(client)
        def ask(tool,right,question,**kw):
            call=dict(id="demo",type="function",function=dict(name=tool,arguments=json.dumps(
                dict(season=2026,left="ANT",right=right))))
            post.return_value=httpx.Response(200,request=httpx.Request("POST","https://example.invalid"),
                json={"choices":[{"message":{"tool_calls":[call]}}]})
            return client.post("/api/chat",json=self.pair|dict(question=question,public=True,**kw)).json()
        result=ask("save_comparison","VER","Сохрани эту пару",view="drivers")
        self.assertEqual(result["steps"][0]["proposal"]["after"]["view"],"drivers")
        self.assertEqual(client.get("/api/comparisons").json(),[])
        token=result["steps"][0]["proposal"]["token"]
        client.post("/api/comparisons/decide",json=dict(token=token,confirm=True))
        target=client.get("/api/comparisons").json()[0]["id"]
        result=ask("update_comparison","RUS","Замени Ферстаппена на Расселла",target=target)
        proposal=result["steps"][0]["proposal"]
        self.assertEqual(proposal["after"]["drivers"],["ANT","RUS"])
        self.assertEqual(client.get("/api/comparisons").json()[0]["drivers"],["ANT","VER"])
        with accounts.store() as db:
            user_id=db.execute("SELECT id FROM users").fetchone()[0]
        for private in (target,user_id,self.password,"Driver_1",token):
            self.assertNotIn(private,json.dumps(post.call_args.kwargs["json"]))
        metrics=sqlite3.connect(main.metrics.database())
        self.addCleanup(metrics.close)
        self.assertEqual(metrics.execute("SELECT user_id FROM trace_owners WHERE trace_id=?",
                                        (result["traceId"],)).fetchone()[0],user_id)


class AuthenticatedTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(main.app.dependency_overrides, {accounts.authenticated:lambda:"test"}))


class ChatAPI(AuthenticatedTest):
    client = TestClient(main.app)
    body = {"public":True,"season":2026,"question":"Сравни 36-й круг Антонелли и Ферстаппена на финальном этапе"}

    def setUp(self):
        super().setUp()
        state = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, F1_STATE_DIR=state, GIGACHAT4_API_KEY="test",
                                     AI_RUN_LIMIT="6", AI_HOURLY_LIMIT="6"))
        self.addCleanup(main.calls.clear)
        self.addCleanup(setattr, main, "run_calls", main.run_calls)
        self.post = self.enterContext(patch("apps.backend.main.httpx.post"))

    def model(self, tool=None, **args):
        message = {"content":"Проверено."}
        if tool:
            message = {"tool_calls":[dict(id=tool, type="function", function=dict(
                name=tool, arguments=json.dumps(dict(season=2026, **args))))]}
        return httpx.Response(200, request=httpx.Request("POST","https://example.invalid"),
                              json={"choices":[{"message": message}]})

    def test_explicit_public_and_clarification(self):
        for update in ({"public":False}, {"drivers":["unknown"]}, {"question":"  "}, {"messages":[]}):
            self.assertEqual(self.client.post("/api/chat",json=self.body|update).status_code,422)
        for question in ("Кто быстрее на 36-м круге?", "Сравни круги ANT и VER на этапе 23"):
            result = self.client.post("/api/chat",json=self.body|dict(question=question)).json()
            self.assertEqual(result["status"],"clarify")
        self.post.assert_not_called()

    def test_hourly_limit_disabled_without_disabling_run_budget(self):
        for value in ("0", "9223372036854775807"):
            with self.subTest(value=value), patch.dict(os.environ, AI_HOURLY_LIMIT=value, AI_RUN_LIMIT="12"):
                main.run_calls = 0
                main.calls.clear()
                for _ in range(12):
                    main.reserve_call()
                self.assertFalse(main.calls)
                with self.assertRaises(main.HTTPException) as exc:
                    main.reserve_call()
                self.assertEqual(exc.exception.status_code, 429)
        self.post.assert_not_called()

    def test_positive_hourly_limit(self):
        main.calls.clear()
        main.run_calls = 0
        with patch.dict(os.environ, AI_HOURLY_LIMIT="1"):
            main.reserve_call()
            with self.assertRaises(main.HTTPException) as exc:
                main.reserve_call()
            self.assertEqual(exc.exception.status_code, 429)

    def test_local_rule_search(self):
        examples = [
            ("A2.2.1","A2.2.1",9,"Points awarded"),
            ("Обязательны ли два пит-стопа в сухой гонке?", "B6.3.6",59,"different specifications"),
            ("предел мощности ERS-K", "C5.2.7",64,"350kW"),
            ("cost cap","D4.1.2",8,"Cost Cap"),
            ("E2.3.1","E2.3.1",5,"Power Unit Cost Cap"),
            ("wind tunnel","F4.3.2",11,"60%"),
        ]
        for question,ref,page,excerpt in examples:
            hit=self.client.post("/api/rules/search",json={"query":question}).json()["sources"][0]
            self.assertEqual((hit["ref"],hit["page"]),(ref,page))
            self.assertIn(excerpt,hit["body"])
            self.assertTrue(hit["url"].endswith(f"{hit['date']}.pdf#page={page}"))
        for query in ("B99.999","B6.3.6 в 2025","правила высадки на Луну"):
            self.assertEqual(main.regulations.search(query),[])
        self.assertEqual([h["page"] for h in main.regulations.search("C5.2.10")],[64,65])
        self.post.assert_not_called()

    def test_two_stops_are_not_two_compounds(self):
        for lang, question, expected in [
            ("ru", "В 2026 году обязательны два пит-стопа в сухой гонке?", "не требование двух пит-стопов"),
            ("en", "Under FIA rules are two pit stops mandatory in a dry race?", "does not require two pit stops"),
        ]:
            self.post.side_effect = [self.model("search_rules", query="B6.3.6"),
                httpx.Response(200, request=httpx.Request("POST","https://example.invalid"),
                    json={"choices":[{"message":{"content":"Да. B6.3.6"}}]})]
            result = self.client.post("/api/chat", json=self.body | dict(question=question, lang=lang)).json()
            self.assertIn(expected, result["answer"])

    def test_rules_agent_grounding(self):
        question=self.body|dict(question="Какой лимит рекуперации за круг по статье C5.2.10?")
        result=self.client.post("/api/chat",json=question|{"season":2025}).json()
        self.assertEqual(result["status"],"error")
        self.post.assert_not_called()
        for cited,expected in [("C5.2.10","ok"),("B99.99","error")]:
            self.post.side_effect=[self.model("search_rules",query="C5.2.10"),
                httpx.Response(200,request=httpx.Request("POST","https://example.invalid"),
                json={"choices":[{"message":{"content":f"Базовый предел 8,5 МДж ({cited})."}}]})]
            result=self.client.post("/api/chat",json=question).json()
            self.assertEqual(result["status"],expected)
            self.assertNotIn("B99.99",result["answer"])
            self.assertEqual(result["steps"][0]["sources"][0]["page"],64)
            self.assertEqual(result["steps"][0]["navigation"]["view"],"rules")
            self.assertEqual(result["steps"][0]["navigation"]["ref"],"C5.2.10")
            sent=self.post.call_args.kwargs["json"]["messages"][-1]
            self.assertEqual(sent["role"],"tool")
            self.assertIn("8.5MJ",sent["content"])

    def test_no_rules_when_index_offline(self):
        with patch.object(main.regulations,"INDEX",main.metrics.database().with_name("missing.sqlite")):
            self.post.return_value=self.model("search_rules",query="B6.3.6")
            result=self.client.post("/api/chat",json=self.body|{"question":"Объясни B6.3.6"}).json()
            self.assertEqual(result["status"],"error")
            self.assertIn("FIA",result["answer"])
            self.assertNotIn("OpenF1",result["answer"])
            self.post.assert_called_once()

    def test_calendar_and_protocol_have_typed_navigation(self):
        self.post.side_effect=[self.model("find_final_race"),
            self.model("filter_results",round=23,position=1),self.model()]
        result=self.client.post("/api/chat",json=self.body|dict(
            question="Кто выиграл финальную гонку 2026 года?")).json()
        self.assertEqual(result["status"],"ok")
        first,second=result["steps"]
        self.assertEqual(first["navigation"],dict(view="weekend",season=2026,round=23,drivers=[],laps=[]))
        self.assertEqual(second["navigation"],dict(view="results",season=2026,round=23,session="R",
                                                    position=1,drivers=[],laps=[]))
        for step in (first,second):
            self.assertNotIn("url",step["navigation"])

    @patch("apps.backend.telemetry.pace")
    def test_two_steps_web_and_android(self, pace):
        def fixture(seconds):
            return dict(length=5281, laps=[dict(n=36,seconds=seconds,sectors=[None]*3,
                        trap=320,out=False)],pits=[],stints=[])
        pace.side_effect=[fixture(88.512),fixture(87.335)]*2
        self.post.side_effect=[self.model("find_final_race"),
            self.model("compare_laps",round=23,left="ANT",right="VER",leftLap=36,rightLap=36),
            self.model()]*2
        replies=[self.client.post("/api/chat",json=self.body,headers=headers).json()
                 for headers in ({},{"Origin":"https://localhost"})]
        self.assertEqual(replies[0]["status"],"ok")
        self.assertEqual(replies[0]["steps"],replies[1]["steps"])
        self.assertIn("1,177 с",replies[0]["steps"][1]["evidence"])
        self.assertEqual(replies[0]["steps"][1]["navigation"],dict(
            view="strategy",season=2026,round=23,drivers=["ANT","VER"],laps=[36,36]))
        self.assertEqual(main.run_calls,6)
        db=sqlite3.connect(main.metrics.database())
        self.addCleanup(db.close)
        for reply in replies:
            self.assertEqual(db.execute("SELECT kind FROM events WHERE trace_id=? ORDER BY id",
                (reply["traceId"],)).fetchall(),[("model",),("tool",),("model",),("tool",),("model",)])
        self.assertEqual(self.client.post("/api/chat",json=self.body).status_code,429)

    @patch("apps.backend.telemetry.pace",side_effect=main.HTTPException(503,"offline"))
    def test_followup_and_outage(self, pace):
        self.post.return_value=self.model("compare_laps",round=23,left="ANT",right="VER",leftLap=36,rightLap=36)
        request=self.body|dict(previous="Кто быстрее на 36-м круге?",question="Этап 23, ANT и VER")
        result=self.client.post("/api/chat",json=request).json()
        self.assertEqual(result["status"],"error")
        self.assertIn("OpenF1",result["answer"])
        self.assertNotIn("evidence",result["steps"][0])
        self.post.assert_called_once()

    @patch("apps.backend.telemetry.pace")
    def test_no_guessed_laps(self, pace):
        self.post.return_value=self.model("compare_laps",round=23,left="ANT",right="VER",leftLap=23,rightLap=23)
        request=self.body|dict(question="Этап 23, сравни ANT и VER на круге 36")
        self.assertEqual(self.client.post("/api/chat",json=request).json()["status"],"clarify")
        pace.assert_not_called()


class API(AuthenticatedTest):
    client = TestClient(main.app)
    pair = {"season": 2026, "left": "antonelli", "right": "max_verstappen"}

    @patch("apps.backend.agent.execute")
    @patch("apps.backend.main.completion")
    def test_missing_season_blocks_guessed_tool(self, completion, execute):
        completion.return_value = {"tool_calls": [{"function": {
            "name": "find_final_race", "arguments": '{"season":2026}'}}]}
        with patch("builtins.print"), self.assertRaisesRegex(SystemExit, "Вместо уточнения"):
            agent.probe("test", 3, clarify=True)
        execute.assert_not_called()
        completion.assert_called_once()

    @patch("apps.backend.metrics.record")
    def test_agent_rejects_bad_tools(self, record):
        with self.assertRaises(KeyError):
            agent.execute({"function": {"name": "unregistered"}}, "test")
        self.assertEqual(record.call_args.args[1], "unknown")
        with self.assertRaises(agent.ValidationError):
            agent.execute({"function": {"name": "filter_results",
                "arguments": '{"season":2026,"position":1,"round":23,"url":"invalid"}'}}, "test")
        self.assertEqual(record.call_args.kwargs["error"], "invalid_arguments")

    def test_driver_comparison_navigation_uses_structured_arguments(self):
        pair=agent.DriverPair(season=2026,left="ANT",right="VER")
        self.assertEqual(agent.navigation(pair,{}),dict(view="drivers",season=2026,
                                                        drivers=["ANT","VER"],laps=[]))

    def test_race_number_and_speed(self):
        key, car, track = main.telemetry.entry(main.DATA, 2026, 23, "max_verstappen")
        self.assertEqual((key, car, track), (11436, 3, (5281, 70)))
        self.assertEqual(main.standings(2026)["calendar"][-1]["speeds"]["max_verstappen"], 217.69)
        with patch("apps.backend.telemetry.fetch") as fetch:
            for path in ("pace/unknown", "trace/unknown/1"):
                self.assertEqual(self.client.get("/api/seasons/2026/races/23/"+path).status_code, 404)
            fetch.assert_not_called()

    def test_distance_and_sensor_gaps(self):
        from datetime import datetime, timedelta, timezone
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        rows = [dict(date=(start+timedelta(seconds=i)).isoformat(), speed=36)
                for i in range(5)]
        integrate = main.telemetry.integrate
        self.assertEqual([p[0] for p in integrate(rows,start,4,40)], [0,10,20,30,40])
        self.assertEqual([p[6] for p in integrate(rows,start,4,40)], [0,1,2,3,4])
        self.assertEqual(integrate(rows[::2],start,4,40), [])
        self.assertEqual(integrate(rows,start,4,100), [])

    def test_ghost_sector_requires_evidence(self):
        lap = dict(seconds=90, sectors=[30,30,30], name="A",lap=1,pitIn=False,pitOut=False)
        other = lap | dict(name="B",seconds=91,sectors=[29,31,31],lap=2)
        for invalid in [lap,other|dict(sectors=[None,31,31]),other|dict(sectors=[29,29,29])]:
            with self.assertRaises(main.HTTPException) as exc:
                main.insights.ghost_sector(dict(laps=[lap,invalid]))
            self.assertEqual(exc.exception.status_code,422)
        result = main.insights.ghost_sector(dict(laps=[other,lap]))
        self.assertEqual(result["gains"],[-1,1,1])
        self.assertTrue(result["differentLaps"])
        self.assertEqual(result["sector"],2)

    @patch("apps.backend.telemetry.httpx.get",side_effect=AssertionError("unexpected network"))
    @patch("apps.backend.main.generate",return_value="К финалу преимущество выросло.")
    def test_ghost_race(self,generate,get):
        for driver, count in (("antonelli",328),("max_verstappen",322)):
            trace = self.client.get(f"/api/seasons/2026/races/23/trace/{driver}/36").json()
            self.assertEqual(len(trace["samples"]),count)
            for a,b in zip(trace["samples"],trace["samples"][1:]):
                self.assertLess(a[6],b[6])
                self.assertLessEqual(a[0],b[0])
        plan = self.pair | dict(round=23,leftLap=36,rightLap=36)
        url = "/api/ghost/analysis"
        result = self.client.post(url,json=plan).json()
        self.assertEqual(result["sector"]["gains"],[.059,.252,.866])
        self.assertEqual(result["sector"]["gap"],1.177)
        self.assertEqual(result["sector"]["sector"],3)
        check = main.insights.ghost_comment
        self.assertEqual(check("Выигрыш 0.866 секунды.",result["sector"],"ru"),"Выигрыш 0,866 секунды.")
        for bad in ["0,865 с", "0.866 км/ч", "10.866 секунды", "0.866 с и 12 м"]:
            self.assertEqual(check(bad,result["sector"],"ru"),"")
        self.assertEqual(set(generate.call_args.args[0]),{"ghost","lang"})
        self.assertEqual(result["source"],"ai")
        self.assertIn("1,177 с",result["summary"])
        self.assertEqual(check("Выигрыш на S3.",result["sector"],"ru"),"Выигрыш на S3.")
        self.assertEqual(self.client.post(url,json=plan|dict(gap=1)).status_code,422)

    def test_ghost_russell_norris(self):
        sector = dict(winner="George Russell", other="Lando Norris", gap=.166,
                      gains=[.154,.141,-.129], sector=1, pit=False, differentLaps=False)
        for lang in ("ru","en"):
            prompt = main.prompts.messages(dict(ghost=sector,lang=lang))
            summary = main.insights.ghost_summary(sector,lang)
            self.assertNotRegex(str(prompt)+summary,r"(?i)pit|differentLaps|false|пит-стоп|разные круги")
            for bad in ("Но здесь pit=false, differentLaps=false.", '"pit": true', "differentLaps"):
                self.assertEqual(main.insights.ghost_comment(bad,sector,lang),"")
        summary = main.insights.ghost_summary(sector,"ru")
        self.assertIn("0,166 с",summary)
        self.assertIn("0,154 с на S1",summary)
        self.assertIn("S3 потерял 0,129 с",summary)
        warning = main.insights.ghost_summary(sector | dict(pit=True,differentLaps=True),"ru")
        self.assertIn("Пит-стоп",warning)
        self.assertIn("разные круги",warning)

    @patch("apps.backend.main.provider_call",side_effect=["Wrong 99", "Biggest gain in S3."])
    def test_ghost_rejected_numbers_are_not_cached(self,provider):
        main.cached_generation.cache_clear()
        self.addCleanup(main.cached_generation.cache_clear)
        plan = self.pair | dict(round=23,leftLap=36,rightLap=36,lang="en")
        def explain():
            return self.client.post("/api/ghost/analysis",json=plan).json()
        first = explain()
        self.assertEqual(first["source"],"timing")
        self.assertIn("1.177 s", first["commentary"])
        self.assertIn("0.866 s", first["commentary"])
        self.assertNotIn("99", first["commentary"])
        second = explain()
        self.assertEqual(second["source"],"ai")
        self.assertEqual(second["commentary"],"Biggest gain in S3.")
        self.assertEqual(explain(),second)
        self.assertEqual(provider.call_count,2)

    @patch("apps.backend.main.generate", return_value="Пример")
    def test_rule_uses_server_context(self, generate):
        url = "/api/rules/analysis"
        for bad in [{"ref":"unknown"}, {"ref":"B7.2.1","text":"private"}]:
            self.assertEqual(self.client.post(url, json=bad).status_code, 422)
        generate.assert_not_called()
        example = self.client.post(url, json={"ref":"B6.3.6"}).json()
        self.assertIn("за одну остановку", example["analysis"])
        generate.assert_not_called()
        answer = self.client.post(url, json={"ref":"B7.2.1"}).json()
        self.assertIn("C5.2.7–10", answer["refs"])
        self.assertIn("350 кВт", generate.call_args.args[0]["rules"]["C5.2.7–10"])

    @patch("apps.backend.main.generate", return_value="Сравнение")
    @patch("apps.backend.telemetry.trace")
    @patch("apps.backend.telemetry.pace")
    def test_lap_analysis(self, pace, trace, generate):
        url = "/api/telemetry/analysis"
        body = self.pair | dict(round=23, leftLap=36, rightLap=36, sensors=True)
        for bad in [{"right":"antonelli"}, {"leftLap":0}, {"data":"private"}]:
            self.assertEqual(self.client.post(url, json=body | bad).status_code, 422)
        pace.assert_not_called()
        generate.assert_not_called()
        def fixture(seconds, sector):
            return dict(length=5281, laps=[dict(n=36, seconds=seconds, sectors=[None,36,sector],
                        trap=320, out=False)], pits=[], stints=[dict(first=32,last=58,age=3,tyre="SOFT")])
        pace.side_effect = [fixture(88.512,33.439),fixture(87.335,32.573)]*2
        trace.return_value = [[2,200,100,0],[4,196,0,100]]
        response = self.client.post(url, json=body, headers={"Origin":"https://localhost"})
        self.assertEqual(response.status_code, 200)
        facts = generate.call_args.args[0]
        self.assertNotIn("S1", facts["gaps"])
        self.assertEqual(facts["gaps"]["S3"], dict(faster="Max Verstappen",seconds=.866))
        self.assertEqual(facts["laps"][0]["estimatedAgeBeforeLap"], 7)
        self.assertEqual(facts["laps"][0]["sensors"]["brakeSamplePct"], 50)
        self.assertIn("B6.3.6", response.json()["refs"])
        previous = self.client.post(url,json=body | dict(season=2025,sensors=False))
        self.assertEqual(previous.json()["refs"], [])
        self.assertNotIn("sensors", previous.json()["evidence"][0])
        self.assertEqual(trace.call_count, 2)

    @patch("apps.backend.main.completion", return_value="Антонелли был быстрее на 3 кругах.")
    @patch("apps.backend.telemetry.pace")
    def test_strategy_keeps_driver_attribution(self, pace, completion):
        def fixture(first, times):
            return dict(length=5281, laps=[dict(n=n, seconds=s, sectors=[None]*3,
                        trap=None, out=False) for n,s in enumerate(times,36)],
                        stints=[dict(first=first,last=58,age=0,tyre="SOFT")], pits=[dict(n=first-1)])
        pace.side_effect = [fixture(32,[88.512,88,89,90]),fixture(35,[87.335,89,88,89])]
        with patch("apps.backend.main.generate", side_effect=lambda f: main.ask_model(
                "test", main.json.dumps(f), "strategy", "test")):
            answer = self.client.post("/api/telemetry/analysis",json=self.pair | dict(
                round=23,leftLap=36,rightLap=36,focus="strategy")).json()
        self.assertIn("Ферстаппен быстрее на 1,177 с",answer["analysis"])
        self.assertIn("Антонелли начал этот отрезок раньше",answer["analysis"])
        self.assertIn("Антонелли — 1, Ферстаппен — 3",answer["analysis"])
        self.assertEqual(answer["commentary"],"")
        self.assertNotIn("Ферстаппен",completion.call_args.args[1][1]["content"])

    def test_histories(self):
        for year in (2025, 2026):
            data = self.client.get(f"/api/seasons/{year}").json()
            for d in data["drivers"]:
                self.assertEqual(len(d["history"]), len(data["rounds"]))
                self.assertEqual(d["history"][-1], d["points"])

    def test_paired_pace_limits_and_pits(self):
        laps = [dict(name="A", lap=10), dict(name="B", lap=10)]
        def source(first, times):
            return dict(stints=[dict(first=first,last=15)], pits=[dict(n=12)],
                        laps=[dict(n=i, seconds=s, out=i==9) for i,s in enumerate(times, 7)])
        sources = [source(7,[90,89,80,89,90,120,92,98]), source(8,[88,90,91,90,89,90,93,89])]
        self.assertEqual(main.insights.paired_pace(laps, sources),
                         dict(numbers=[8,10,11,13], faster="A", medianGap=1, winsByDriver=[3,1]))
        laps[1]["lap"] = 11
        self.assertIsNone(main.insights.paired_pace(laps, sources))

    @patch("apps.backend.main.completion", return_value="Разбор")
    def test_model_receives_readable_facts(self, completion):
        with patch("apps.backend.main.generate", side_effect=lambda f: main.ask_model(
                "test", main.json.dumps(f), "compare", "test")):
            self.client.post("/api/compare", json=self.pair)
        system, data = completion.call_args.args[1]
        self.assertIn("гоночный инженер", system["content"])
        self.assertIn("очки за уикенд", data["content"])
        for field in ("peakGap", "teamId", "history", "shrank", "max_verstappen"):
            self.assertNotIn(field, data["content"])

    def test_map_and_contributions(self):
        for year in (2025, 2026):
            season = main.standings(year)
            for team in season["teams"]:
                self.assertEqual(sum(team["scores"].values()), team["points"])
            for race in season["calendar"]:
                self.assertLessEqual(race["start"], race["date"])
                self.assertTrue(-180 <= race["lon"] <= 180 and -60 <= race["lat"] <= 84)
                self.assertGreaterEqual(len(race["participants"]), 2)
                self.assertTrue(set(race["participants"]) <= {d["id"] for d in season["drivers"]})

    @patch("apps.backend.main.generate",return_value="Example")
    def test_language_in_analysis_payload(self, generate):
        self.client.post("/api/compare", json=self.pair | {"lang":"en"})
        self.assertEqual(generate.call_args.args[0]["lang"], "en")
        self.assertEqual(self.client.post("/api/compare", json=self.pair | {"lang":"unknown"}).status_code,422)
        generate.assert_called_once()

    @patch("apps.backend.main.generate", return_value="Тестовый ответ")
    def test_android_and_web(self, generate):
        web = self.client.post("/api/compare", json=self.pair)
        android = self.client.post("/api/compare", json=self.pair, headers={"Origin": "https://localhost"})
        self.assertEqual(android.headers["access-control-allow-origin"], "https://localhost")
        self.assertEqual(web.status_code, 200)
        self.assertEqual(android.json(), web.json())
        self.assertEqual(generate.call_args_list[0], generate.call_args_list[1])
        self.assertEqual(generate.call_args.args[0]["gap"], 101)

    @patch("apps.backend.main.generate")
    def test_reject_arbitrary_input(self, generate):
        for edit in [{"right": "antonelli"}, {"left": "unknown"}, {"prompt": "test"}]:
            self.assertEqual(self.client.post("/api/compare", json=self.pair | edit).status_code, 422)
        generate.assert_not_called()

    @patch.dict(os.environ, {"GIGACHAT4_API_KEY": ""})
    def test_without_key(self):
        self.assertEqual(self.client.post("/api/compare", json=self.pair).status_code, 503)

    @patch.dict(os.environ, {"GIGACHAT4_API_KEY": "test", "AI_RUN_LIMIT": "1"})
    @patch("apps.backend.main.ask_model", return_value="Разбор")
    def test_limit_keeps_cached_pair_available(self, ask):
        state = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, F1_STATE_DIR=state))
        self.addCleanup(main.cached_generation.cache_clear)
        self.addCleanup(main.calls.clear)
        self.addCleanup(setattr, main, "run_calls", main.run_calls)
        self.assertEqual(self.client.post("/api/compare", json=self.pair).status_code, 200)
        self.assertEqual(self.client.post("/api/compare", json=self.pair | {"right":"russell"}).status_code, 429)
        self.assertEqual(self.client.post("/api/compare", json=self.pair).json()["analysis"], "Разбор")
        ask.assert_called_once()

    @patch("apps.backend.main.httpx.post")
    def test_metrics_cache_and_provider_failures(self, post):
        state = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, F1_STATE_DIR=state, GIGACHAT4_API_KEY="secret-test",
                                     AI_RUN_LIMIT="5", AI_HOURLY_LIMIT="5"))
        self.addCleanup(main.cached_generation.cache_clear)
        self.addCleanup(main.calls.clear)
        self.addCleanup(setattr, main, "run_calls", main.run_calls)
        request = httpx.Request("POST", "https://example.invalid")
        post.side_effect = [
            httpx.Response(200, request=request, json={
                "choices": [{"message": {"content": "private-answer"}}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 7}}),
            httpx.Response(429, request=request, text="private-error"),
            httpx.ReadTimeout("private-error"),
            httpx.Response(200, request=request, json={"choices": []}),
        ]
        for expected in [200, 200, 502, 502, 502]:
            pair = self.pair if expected == 200 else self.pair | {"lang": "en"}
            self.assertEqual(self.client.post("/api/compare", json=pair).status_code, expected)
        cache, model = main.metrics.summary()
        self.assertEqual((cache["events"], post.call_count, main.run_calls), (1, 4, 4))
        self.assertEqual((model["events"], model["errors"], model["missing_usage"]), (4, 3, 3))
        self.assertEqual((model["input_tokens"], model["output_tokens"]), (20, 7))
        self.assertTrue({"estimated_cost", "currency", "unpriced_calls"}.isdisjoint(model))
        db = sqlite3.connect(main.metrics.database())
        self.addCleanup(db.close)
        rows = db.execute("SELECT trace_id,error FROM events ORDER BY id").fetchall()
        self.assertEqual(len(set(row[0] for row in rows)), 5)
        self.assertEqual([row[1] for row in rows], [None, None, "http_429", "timeout", "invalid_response"])
        dump = "\n".join(db.iterdump())
        for value in ("private-answer", "private-error", "secret-test", "antonelli"):
            self.assertNotIn(value, dump)

    def test_final_race_and_constructor_standings(self):
        data = self.client.get("/api/seasons/2026").json()
        self.assertEqual(data["teams"][0]["points"], 736)
        weekend = self.client.get("/api/seasons/2026/races/23").json()
        race = next(s for s in weekend["sessions"] if s["code"] == "R")
        self.assertEqual(race["rows"][0]["driver"], "Verstappen")
        self.assertEqual(next(r for r in race["rows"] if r["fastest"])["best"], "1:27.335")
        self.assertNotIn("results", data["calendar"][-1])

    def test_sprint_schedule_and_gaps(self):
        sessions = self.client.get("/api/seasons/2026/races/2").json()["sessions"]
        self.assertEqual([s["code"] for s in sessions], ["FP1", "SQ", "S", "Q", "R"])
        self.assertEqual(sessions[1]["rows"][0]["times"][-1], "1:31.520")
        self.assertEqual(sessions[1]["weather"]["samples"], 44)
        vegas = self.client.get("/api/seasons/2026/races/21").json()["sessions"][0]
        self.assertTrue(vegas["weather"]["rain"])
        self.assertEqual(vegas["rows"], [])
        self.assertEqual(self.client.get("/api/seasons/2025/races/90").status_code, 404)

    @patch("apps.backend.main.news.feed")
    @patch("apps.backend.main.generate", return_value="Сравнение")
    def test_news_payload_is_server_selected(self, generate, feed):
        items = [dict(id=str(n)*16, source="RaceFans", date=None, title=f"News {n}",
                      excerpt="Public", url="https://www.racefans.net/") for n in range(2)]
        feed.return_value = {"items":items}
        ids = [row["id"] for row in reversed(items)]
        url = "/api/news/analysis"
        for bad in [{"ids":[]}, {"ids":ids*2}, {"ids":ids,"prompt":"private"}, {"ids":["f"*16]}]:
            self.assertIn(self.client.post(url, json=bad).status_code, (404,422))
        generate.assert_not_called()
        self.assertEqual(self.client.post(url, json={"ids":ids}).status_code, 200)
        stories = generate.call_args.args[0]["stories"]
        self.assertEqual([s["title"] for s in stories], ["News 1", "News 0"])
        self.assertNotIn("url", stories[0])

    def test_news_rejects_external_links_and_duplicates(self):
        item = '<item><title>Title</title><link>{}</link><description>&lt;b&gt;Teaser&lt;/b&gt;</description></item>'
        xml = '<rss><channel>' + ''.join(item.format(link) for link in [
            "https://www.racefans.net/news/?utm_campaign=x", "https://www.racefans.net/news/",
            "https://www.racefans.net.example.org/", "javascript:alert(1)"]) + '</channel></rss>'
        rows = main.news.parse("RaceFans", xml.encode())
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["excerpt"],"Teaser")
