import os
from pathlib import Path
import sys
import tempfile
import unittest
import asyncio

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
TMP=tempfile.TemporaryDirectory()
os.environ["CAD_LEARNING_HOME"]=TMP.name
import server as s
import install

class TestLearning(unittest.TestCase):
    def setUp(self):
        for p in Path(TMP.name).glob("knowledge.sqlite3*"):
            p.unlink()
    def test_persistence_scope_and_search(self):
        r=s.remember("correction","Размеры вала","Брать размер из задания","Пользователь",True,"shaft","drawing","Размер из образца")
        self.assertEqual(s.health()["active_entries"],1)
        self.assertEqual(s.search("вал","shaft","drawing")["entries"][0]["id"],r["id"])
        self.assertFalse(s.search("вал","other","drawing")["entries"])
        self.assertFalse(s.search("вал","shaft","part")["entries"])
        self.assertEqual(s.prepare_task("вал","shaft","drawing")["rules_and_corrections"][0]["id"],r["id"])
    def test_confirmation_and_supersession(self):
        with self.assertRaises(ValueError):
            s.remember("rule","test","test","test",False)
        x=s.remember("rule","test","first","user",True)["id"]
        y=s.remember("rule","test","new","user",True,supersedes=x)["id"]
        self.assertEqual(s.list_knowledge()["entries"][0]["id"],y)
        self.assertEqual(s.history(x)["entry"]["active"],0)
        s.disable(y,"old",True)
        self.assertEqual(s.health()["active_entries"],0)
    def test_review(self):
        def dim(label,actual,plus="0.2",evidence="CAD measurement"):
            return s.Dimension(label=label,expected="10",actual=actual,unit="mm",
                               tolerance_minus="0.1",tolerance_plus=plus,
                               requirement_source="source",measurement_evidence=evidence)
        report=s.review("test.cdw","drawing",[dim("A","10.2"),dim("B","9.8"),dim("C","10",None)],[])
        self.assertEqual([x["status"] for x in report["dimensions"]],["pass","fail","unknown"])
        self.assertEqual(report["overall"],"issues_found")
        self.assertEqual(report["summary"]["unknown"],8)
        report=s.review("test.cdw","drawing",[dim("A","10")],[s.Observation(check_id=k,status="pass",evidence="test") for k in s.CHECKS["drawing"]])
        self.assertEqual(report["overall"],"submitted_checks_passed")
        self.assertEqual(s.review("test.cdw","drawing",[],[])["overall"],"incomplete")
        with self.assertRaises(ValueError):
            s.review("test.cdw","drawing",[dim("A","10"),dim("A","10")],[])
    def test_install_preserves_config(self):
        with tempfile.TemporaryDirectory() as root:
            config=Path(root)/"config.toml"
            skill=Path(root)/"skills"/"SKILL.md"
            original=b'[mcp_servers.kompas]\ncommand = "original"\n'
            config.write_bytes(original)
            install.setup(config,skill,r'C:\Program Files\Python\python.exe',r'C:\CAD Learning\server.py')
            self.assertTrue(config.read_bytes().startswith(original))
            self.assertTrue(skill.exists())
            saved=config.read_bytes()
            install.setup(config,skill,r'C:\Program Files\Python\python.exe',r'C:\CAD Learning\server.py')
            self.assertEqual(config.read_bytes(),saved)
            with self.assertRaises(RuntimeError):
                install.setup(config,skill,"other","server")
            self.assertEqual(config.read_bytes(),saved)
    def test_mcp_stdio(self):
        from mcp import ClientSession,StdioServerParameters
        from mcp.client.stdio import stdio_client
        async def interact():
            params=StdioServerParameters(command=sys.executable,args=[str(Path(s.__file__))],env=dict(os.environ))
            async with stdio_client(params) as (read,write):
                async with ClientSession(read,write) as session:
                    await session.initialize()
                    tools=await session.list_tools()
                    self.assertEqual(len(tools.tools),11)
                    result=await session.call_tool("health",{})
                    self.assertFalse(result.isError)
                    r=await session.call_tool("remember",{"kind":"rule","title":"Тест","body":"Не угадывать","source":"Тест","user_confirmed":True})
                    self.assertFalse(r.isError)
                    r=await session.call_tool("prepare_task",{"task":"чертеж"})
                    self.assertFalse(r.isError)
                    self.assertIn("Не угадывать",r.content[0].text)
            # New process confirms persistence.
            async with stdio_client(params) as (read,write):
                async with ClientSession(read,write) as session:
                    await session.initialize()
                    r=await session.call_tool("search",{"query":"угадывать"})
                    self.assertIn("Не угадывать",r.content[0].text)
        asyncio.run(interact())

if __name__=="__main__":
    unittest.main(verbosity=2)
