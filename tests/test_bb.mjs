import {DatabaseSync} from "node:sqlite";
import assert from "node:assert/strict";
import {mkdtempSync,rmSync,mkdirSync,writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {join,resolve,dirname} from "node:path";
import {fileURLToPath} from "node:url";
import {execFileSync} from "node:child_process";
import activate from "../bb-server.js";
const folder=mkdtempSync(join(tmpdir(),"cad-learning-test-"));
const path=join(folder,"data.db");
const shared=join(folder,"shared"), docs=join(folder,"docs");
mkdirSync(shared); mkdirSync(docs);
process.env.CAD_LEARNING_HOME=shared;
process.env.CAD_LEARNING_MATERIALS=docs;
writeFileSync(join(docs,"drawing.txt"),"Проверка диаметра вала");
const python=execFileSync("python",["-c","import sys;print(sys.executable)"],{encoding:"utf8"}).trim();
writeFileSync(join(shared,"materials-runtime.json"),JSON.stringify({python,script:resolve(dirname(fileURLToPath(import.meta.url)),"../materials.py")}));

function harness(){
  const db=new DatabaseSync(path),tools=new Map();
  let cli;
  activate({storage:{database:()=>db,migrate:(db,sql)=>sql.forEach(x=>db.exec(x))},agents:{registerTool:t=>tools.set(t.name,t)},cli:{register:c=>cli=c}});
  return {db,tools,cli,call:async (name,a={})=>{const x=await tools.get("cad_learning_"+name).execute(a);if(typeof x!=="string")throw Error(x.content[0].text);return JSON.parse(x);}};
}
try{
  let h=harness();
  assert.equal(h.tools.size,11);
  assert.equal((await h.call("materials_search",{query:"диаметра"})).results[0].path,"drawing.txt");
  assert.equal((await h.call("health")).active_entries,0);
  const a={kind:"correction",title:"Вал",body:"Размер из задания",mistake:"Размер из образца",source:"user",scope:"project",doc_type:"drawing",user_confirmed:true};
  await assert.rejects(h.call("remember",{...a,user_confirmed:false}));
  const saved=await h.call("remember",a);
  assert.equal((await h.call("remember",a)).status,"already_saved");
  assert.equal((await h.call("search",{scope:"other",query:"Вал"})).entries.length,0);
  assert.equal((await h.call("prepare_task",{scope:"project",task:"Вал",doc_type:"drawing"})).rules_and_corrections[0].id,saved.id);
  const d={label:"D",expected:"20",actual:"20.2",unit:"mm",tolerance_minus:"0.1",tolerance_plus:"0.2",requirement_source:"source",measurement_evidence:"measurement"};
  const report=await h.call("review",{document:"x",doc_type:"drawing",dimensions:[d,{...d,label:"B",actual:"20.200000000001"},{...d,label:"C",tolerance_plus:null}],observations:[]});
  assert.deepEqual(report.dimensions.map(x=>x.status),["pass","fail","unknown"]);
  assert.equal(report.overall,"issues_found");
  h.db.close();h=harness();
  assert.equal((await h.call("search",{scope:"project",query:"Вал"})).entries.length,1);
  const updated=await h.call("remember",{...a,body:"Исправленное правило",supersedes:saved.id});
  assert.equal((await h.call("history",{entry_id:saved.id})).entry.active,0);
  await h.call("disable",{entry_id:updated.id,reason:"test",user_confirmed:true});
  assert.equal((await h.call("health")).active_entries,0);
  assert.equal((await h.cli.run(["health"])).exitCode,0);
  assert.equal((await h.cli.run(["call","search","{}"])).exitCode,0);
  h.db.close();
  console.log("BB adapter tests passed: 11 registrations, shared materials bridge, SQLite persistence, rules, replacement, scope, exact tolerance checks, CLI.");
}finally{rmSync(folder,{recursive:true,force:true});}
