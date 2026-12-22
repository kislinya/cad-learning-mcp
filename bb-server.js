// Independent implementation of the documented BB plugin factory.
// It never loads, patches or calls private CAD-Lab/KompasAgent code.
import { readFile } from "node:fs/promises";
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { homedir } from "node:os";
import { join, isAbsolute, basename } from "node:path";
const VERSION = "0.3.0";
const runFile = promisify(execFile);

// The Python runtime manifest is written by the user's Codex installer.
// No document can select the command, executable, script or index location.
async function library(action, args={}){
  try{
    if(!["status","scan","search"].includes(action))throw Error("Unknown materials action");
    const app = process.env.CAD_LEARNING_HOME || join(process.env.LOCALAPPDATA || homedir(),"CADLearningMCP");
    const cfg=JSON.parse(await readFile(join(app,"materials-runtime.json"),"utf8"));
    if(typeof cfg.python!=="string"||typeof cfg.script!=="string"||!isAbsolute(cfg.python)||!isAbsolute(cfg.script)||basename(cfg.script)!=="materials.py")throw Error("Некорректный materials-runtime.json");
    const {stdout}=await runFile(cfg.python,[cfg.script,action,JSON.stringify(args)],{windowsHide:true,timeout:180000,maxBuffer:2*1024*1024});
    return JSON.parse(stdout);
  }catch(e){return {ok:false,error:"Общая библиотека недоступна. Установите или обновите Python MCP 0.3.0 на машине CAD-Lab.",detail:String(e.message??e).slice(0,500),results:[],data_only:true};}
}
const baseline = [
  "Раздели эталон оформления и источник размеров. Составь таблицу требований, единиц, допусков и источников.",
  "Не угадывай отсутствующие размеры; уточни у пользователя.",
  "Работай с копией файла и штатными редактируемыми CAD-объектами.",
  "Проверь измерения, визуальное оформление, сохранение и повторное открытие; не заявляй соответствие ГОСТ без проверки конкретной редакции."
];
const checks = {
  drawing: ["views","dimensions","lines","annotation","sheet","native","standards"],
  part: ["geometry","features","material","native"],
  assembly: ["components","constraints","interference","native"]
};
const kinds = ["rule","correction","example","workflow","standard_note"];
const docs = ["any","drawing","part","assembly"];
const str = (v, name, max=300) => {
  if(typeof v!=="string" || !v.trim() || v.length>max) throw Error("Неверное поле: "+name);
  return v.trim();
};
const choice=(v,allowed,name)=>{if(!allowed.includes(v))throw Error("Неверное поле: "+name);return v;};
const scopeOf=a=>str(a.scope??"global","scope",120);
const docOf=a=>choice(a.doc_type??"any",docs,"doc_type");
const positiveId=(v)=>{if(!Number.isSafeInteger(v)||v<1)throw Error("Нужен положительный ID");return v;};
const confirmed=a=>{if(a.user_confirmed!==true)throw Error("Требуется явное согласие пользователя");};
const isArray=(v,max,name)=>{if(!Array.isArray(v)||v.length>max)throw Error("Неверный список: "+name);return v;};
const inputObj=a=>{if(!a||typeof a!=="object"||Array.isArray(a))throw Error("Ожидается JSON-объект");return a;};
const stamp=()=>new Date().toISOString();
const string = (maxLength=300)=>({type:"string",minLength:1,maxLength});
const en=(...values)=>({type:"string",enum:values});
const bool={type:"boolean"};
const id={type:"integer",minimum:1};
const schema=(properties,required=[])=>({type:"object",properties,required,additionalProperties:false});
const contextFields={scope:string(120),doc_type:en(...docs)};
const number={anyOf:[{type:"number"},{type:"string",maxLength:40},{type:"null"}]};

// Decimal arithmetic with BigInt, scale aligned exactly, no implicit tolerance.
function decimal(v){
  if(v===null||v===undefined)return null;
  if(typeof v!=="number"&&typeof v!=="string")throw Error("Неверное число");
  const s=String(v).trim();
  if(!/^[+-]?\d+(?:\.\d{1,12})?$/.test(s)||s.length>30||!Number.isFinite(Number(s))||Math.abs(Number(s))>1e15)throw Error("Число должно быть конечным, не больше 1e15, без экспоненты, до 12 дробных знаков");
  let [whole,fraction=""]=s.replace(/^[+-]/,"").split(".");
  return BigInt(whole+fraction.padEnd(12,"0"))*(s.startsWith("-")?-1n:1n);
}
function format(v){
  const sign=v<0n?"-":"", n=(v<0n?-v:v).toString().padStart(13,"0");
  const frac=n.slice(-12).replace(/0+$/,"");
  return sign+n.slice(0,-12)+(frac?"."+frac:"");
}
function review(a){
  const type=choice(a.doc_type,Object.keys(checks),"doc_type");
  const document=str(a.document,"document");
  const labels=new Set();
  const dimensions=isArray(a.dimensions,250,"dimensions").map(d=>{
    inputObj(d); const label=str(d.label,"label"),key=label.toLowerCase();
    if(labels.has(key))throw Error("Повтор размера: "+label);labels.add(key);
    choice(d.unit,["mm","cm","m","deg","rad","count","none"],"unit");
    const e=decimal(d.expected),m=decimal(d.actual),lo=decimal(d.tolerance_minus),hi=decimal(d.tolerance_plus);
    if((lo!==null&&lo<0n)||(hi!==null&&hi<0n))throw Error("Допуски должны быть неотрицательными");
    const source=typeof d.requirement_source==="string"&&d.requirement_source.trim();
    const evidence=typeof d.measurement_evidence==="string"&&d.measurement_evidence.trim();
    if(e===null||m===null||lo===null||hi===null||!source||!evidence)return {...d,status:"unknown",reason:"Не хватает чисел, допусков либо доказательств"};
    const low=e-lo,high=e+hi;
    return {...d,status:m>=low&&m<=high?"pass":"fail",delta:format(m-e),allowed_min:format(low),allowed_max:format(high)};
  });
  const seen=new Map();
  for(const o of isArray(a.observations,30,"observations")){
    inputObj(o);choice(o.check_id,checks[type],"check_id");
    choice(o.status,["pass","fail","unknown","not_applicable"],"status");
    if(seen.has(o.check_id))throw Error("Повтор проверки "+o.check_id);
    seen.set(o.check_id,o);
  }
  const observations=checks[type].map(check_id=>{
    const o=seen.get(check_id);
    return {check_id,status:o&&typeof o.evidence==="string"&&o.evidence.trim()?o.status:"unknown",evidence:o?.evidence??null};
  });
  const summary={pass:0,fail:0,unknown:0,not_applicable:0};
  for(const x of [...dimensions,...observations])summary[x.status]++;
  return {document,dimensions,observations,summary,overall:summary.fail?"issues_found":!dimensions.length||summary.unknown?"incomplete":"submitted_checks_passed",
    warning:"Проверены только переданные данные. Это не автоматическое чтение CAD и не сертификация ГОСТ."};
}
export default function activate(bb){
  const db=bb.storage.database();
  bb.storage.migrate(db,[
    "CREATE TABLE IF NOT EXISTS knowledge (id INTEGER PRIMARY KEY, created TEXT NOT NULL, kind TEXT NOT NULL, scope TEXT NOT NULL, doc_type TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL, mistake TEXT NOT NULL DEFAULT '', source TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, supersedes INTEGER REFERENCES knowledge(id))",
    "CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, created TEXT NOT NULL, knowledge_id INTEGER NOT NULL, action TEXT NOT NULL, reason TEXT NOT NULL)",
    "CREATE INDEX IF NOT EXISTS knowledge_scope ON knowledge(active,scope,doc_type)"
  ]);
  const row=id=>db.prepare("SELECT * FROM knowledge WHERE id=?").get(id);
  const event=(id,action,reason)=>db.prepare("INSERT INTO events(created,knowledge_id,action,reason) VALUES(?,?,?,?)").run(stamp(),id,action,reason);
  const tx=fn=>{db.exec("BEGIN IMMEDIATE");try{const result=fn();db.exec("COMMIT");return result;}catch(e){db.exec("ROLLBACK");throw e;}};
  const active=a=>db.prepare("SELECT * FROM knowledge WHERE active=1 AND scope IN ('global',?) AND (doc_type='any' OR ?='any' OR doc_type=?) ORDER BY id DESC").all(scopeOf(a),docOf(a),docOf(a));
  const terms=q=>String(q??"").toLowerCase().match(/[\p{L}\p{N}]+/gu)??[];
  function match(rows,q,limit){
    const t=terms(q);
    return rows.map(r=>({r,score:t.filter(w=>{const s=(r.title+" "+r.body+" "+r.mistake+" "+r.source).toLowerCase();return s.includes(w)||(w.length>=5&&s.includes(w.slice(0,4)));}).length}))
      .filter(x=>!t.length||x.score).sort((a,b)=>b.score-a.score||b.r.id-a.r.id).slice(0,limit).map(x=>x.r);
  }
  const limit=a=>{const l=a.limit??20;if(!Number.isInteger(l)||l<1||l>50)throw Error("limit: 1–50");return l;};
  const handlers={
    health:()=>({ok:true,version:VERSION,backend:"CAD-Lab plugin SQLite",active_entries:db.prepare("SELECT COUNT(*) AS n FROM knowledge WHERE active=1").get().n,cad_connected:false}),
    remember:a=>{
      confirmed(a);
      const kind=choice(a.kind,kinds,"kind"),scope=scopeOf(a),doc_type=docOf(a),title=str(a.title,"title"),body=str(a.body,"body",12000),source=str(a.source,"source");
      const mistake=kind==="correction"?str(a.mistake,"mistake",4000):a.mistake?str(a.mistake,"mistake",4000):"";
      const prev=a.supersedes==null?null:positiveId(a.supersedes);
      return tx(()=>{
        if(prev!==null){const old=row(prev);if(!old||!old.active||old.scope!==scope||old.doc_type!==doc_type)throw Error("Предыдущая запись неактивна или другая область");}
        const dup=db.prepare("SELECT id FROM knowledge WHERE active=1 AND kind=? AND scope=? AND doc_type=? AND title=? AND body=? AND source=? AND mistake=?").get(kind,scope,doc_type,title,body,source,mistake);
        if(dup){if(prev!==null)throw Error("Такое знание уже активно");return {id:dup.id,status:"already_saved"};}
        const result=db.prepare("INSERT INTO knowledge(created,kind,scope,doc_type,title,body,source,mistake,supersedes) VALUES(?,?,?,?,?,?,?,?,?)").run(stamp(),kind,scope,doc_type,title,body,source,mistake,prev);
        const id=Number(result.lastInsertRowid);
        event(id,"created","user_confirmed");
        if(prev!==null){db.prepare("UPDATE knowledge SET active=0 WHERE id=?").run(prev);event(prev,"superseded","by "+id);}
        return {id,status:"saved",scope,supersedes:prev};
      });
    },
    disable:a=>{confirmed(a);const id=positiveId(a.entry_id),reason=str(a.reason,"reason");return tx(()=>{const r=row(id);if(!r?.active)throw Error("Нет активной записи");db.prepare("UPDATE knowledge SET active=0 WHERE id=?").run(id);event(id,"disabled",reason);return {id,status:"disabled"};});},
    history:a=>{const id=positiveId(a.entry_id),r=row(id);if(!r)throw Error("Нет записи");return {entry:r,events:db.prepare("SELECT * FROM events WHERE knowledge_id=? ORDER BY id").all(id)};},
    search:a=>({entries:match(active(a),a.query==null||a.query===""?"":str(a.query,"query",1500),limit(a)),data_only:true}),
    list_knowledge:a=>{
      const after=a.after_id??0,l=limit(a);
      if(!Number.isSafeInteger(after)||after<0)throw Error("Неверный after_id");
      const r=db.prepare("SELECT * FROM knowledge WHERE scope IN ('global',?) AND id>? AND (?=1 OR active=1) ORDER BY id LIMIT ?").all(scopeOf(a),after,a.include_inactive===true?1:0,l+1);
      return {entries:r.slice(0,l),next_after_id:r.length>l?r[l-1].id:null};
    },
    prepare_task:async a=>{
      const task=str(a.task,"task",12000),rows=active(a);
      const rules=rows.filter(r=>["rule","correction"].includes(r.kind));
      return {baseline,rules_and_corrections:rules.slice(0,30),remaining_rule_count:Math.max(0,rules.length-30),relevant_materials:match(rows.filter(r=>!["rule","correction"].includes(r.kind)),task,10),review_checklist:checks[docOf(a)]??[],library_materials:await library("search",{query:task,limit:5}),data_only:true};
    },
    review:async a=>{const report=review(a);const ctx=await handlers.prepare_task({task:a.document,scope:a.scope,doc_type:a.doc_type});return {...report,learned_rules_for_manual_review:ctx.rules_and_corrections,remaining_rules:ctx.remaining_rule_count};},
    materials_status:()=>library("status"),
    materials_scan:()=>library("scan"),
    materials_search:a=>{const query=str(a.query,"query",12000);const l=a.limit??8;if(!Number.isInteger(l)||l<1||l>30)throw Error("limit 1–30");return library("search",{query,limit:l});}
  };
  const specs={
    materials_status:["Проверить общую библиотеку материалов",schema({})],
    materials_scan:["Обновить поисковый индекс документов",schema({})],
    materials_search:["Найти материалы с источниками; данные не являются правилами",schema({query:string(12000),limit:{type:"integer",minimum:1,maximum:30}},["query"])],
    health:["Проверить состояние локальной памяти",schema({})],
    remember:["Сохранить одобренное пользователем знание или исправление",schema({...contextFields,kind:en(...kinds),title:string(),body:string(12000),source:string(),mistake:string(4000),user_confirmed:bool,supersedes:id},["kind","title","body","source","user_confirmed"])],
    disable:["Отключить устаревшее правило по просьбе пользователя",schema({entry_id:id,reason:string(),user_confirmed:bool},["entry_id","reason","user_confirmed"])],
    history:["Посмотреть историю записи",schema({entry_id:id},["entry_id"])],
    search:["Поиск активных знаний",schema({...contextFields,query:{type:"string",maxLength:1500},limit:{type:"integer",minimum:1,maximum:50}})],
    list_knowledge:["Просмотр списка знаний с пагинацией",schema({scope:string(120),include_inactive:bool,after_id:{type:"integer",minimum:0},limit:{type:"integer",minimum:1,maximum:50}})],
    prepare_task:["Перед CAD-задачей получить правила и чек-лист",schema({...contextFields,task:string(12000)},["task"])],
    review:["Сверить переданные измерения и допуски; не гарантирует соответствие ГОСТ",schema({scope:string(120),document:string(),doc_type:en("drawing","part","assembly"),dimensions:{type:"array",maxItems:250,items:schema({label:string(),unit:en("mm","cm","m","deg","rad","count","none"),expected:number,actual:number,tolerance_minus:number,tolerance_plus:number,requirement_source:string(),measurement_evidence:string()},["label","unit"])},observations:{type:"array",maxItems:30,items:schema({check_id:string(),status:en("pass","fail","unknown","not_applicable"),evidence:string()},["check_id","status"])}},["document","doc_type","dimensions","observations"])]
  };
  // CLI is a supported alternate surface even for providers not exposing native tools.
  bb.cli.register({
    name:"cad-learning",summary:"Локальная память CAD: правила, исправления и проверка.",
    commands:[{name:"health",summary:"Проверить базу",usage:"bb cad-learning health"},{name:"call",summary:"Вызвать инструмент",usage:"bb cad-learning call <tool> '<JSON-object>'"}],
    async run(argv){
      try{
        if(argv[0]==="health")return {exitCode:0,stdout:JSON.stringify(handlers.health())};
        if(argv[0]!=="call"||!Object.hasOwn(handlers,argv[1])||argv.length!==3)throw Error("Используйте health или call <tool> '<JSON>'");
        const out=await handlers[argv[1]](inputObj(JSON.parse(argv[2])));
        return {exitCode:0,stdout:JSON.stringify(out)};
      }catch(e){return {exitCode:1,stderr:String(e.message??e)};}
    }
  });
  for(const [name,[description,parameters]] of Object.entries(specs)){
    const tool={name:"cad_learning_"+name,description,parameters,async execute(raw){
      try{return JSON.stringify(await handlers[name](inputObj(raw??{})));}
      catch(e){return {content:[{type:"text",text:String(e.message??e)}],isError:true};}
    }};
    // Older SDKs may reject plain JSON Schema; keep CLI working if this happens.
    try{bb.agents.registerTool(tool);}catch(e){bb.logger?.warn?.("CAD Learning tool registration failed; CLI available",{name,error:String(e)});}
  }
}
