"""Relay C: offline end-user oracles for cleanup and UI; Node VM is not a browser."""
import codecs
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "skills/humanizer-ru/scripts/clean_paste.py"
ENGINE = ROOT / "site/check/engine.js"


def clean_cases():
    url = "https://docs.invalid/ref"
    tag = "?utm_source=openai"
    # These ASCII and Cyrillic keys must still refer to *different* entries.
    key = "з" + "a" + "каз"
    body = '{"заказ":"Принят","' + key + '":"Другой","текст":"[cite: 1]"}'
    block = "~~~json\r" + body + "\r~~~"
    rows = [
        ("tilde fence CR only", "До\u200b этого\r" + block, "До этого\r" + block, {"invisible": 1}),
        ("autolink literal punctuation", "<" + url + tag + ".>", "<" + url + tag + ".>", {}),
        ("title and author suffix", '[инфо](  ' + url + tag + '~ "справка")',
         '[инфо](  ' + url + tag + '~ "справка")', {}),
        ("unwrapped author suffix", url + tag + "_.", url + tag + "_.", {}),
        ("known wrapper", "~~" + url + tag + "~~!", "~~" + url + "~~!", {"utm": 1}),
        ("phrase wrapper", "~~см. " + url + tag + "~~.", "~~см. " + url + "~~.", {"utm": 1}),
        ("field only", "[ссылка](HTTPS://docs.invalid/ref?a=1&amp;x=2&utm_source=openai#)",
         "[ссылка](HTTPS://docs.invalid/ref?a=1&amp;x=2#)", {"utm": 1}),
    ]
    return rows


JS_UI = r"""
const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict');
const notes = require('./site/sverka/notes.js'), diff = require('./site/sverka/diff.js'),
      facts = require('./site/check/facts.js');
function node() {
  const events = new Map();
  return {value:'',textContent:'',hidden:false,dataset:{},children:[],
    addEventListener:(k,f)=>events.set(k,f), fire(k='click'){return events.get(k)({preventDefault(){}});},
    append(...a){this.children.push(...a);}, replaceChildren(...a){this.children=a;},
    classList:{toggle(){},add(){},remove(){}}, setAttribute(){},removeAttribute(){},focus(){},
    scrollIntoView(){},querySelectorAll(){return [];}};
}
function store() {
  const map=new Map([['unrelated','sentinel']]); let failAt=0, writes=0;
  return {map, getItem:k=>map.get(k) ?? null, removeItem:k=>map.delete(k),
    failOn(n){failAt=n;writes=0;}, setItem(k,v){if(++writes===failAt)throw Error('quota');map.set(k,v);}};
}
function surface(st) {
  const elems=new Map(); const el=id=>{if(!elems.has(id))elems.set(id,node());return elems.get(id);};
  const d=Object.assign(node(),{getElementById:el,createElement:node,createTextNode:s=>({textContent:s}),documentElement:node()});
  const copied=[]; const c={document:d,console,HumanizerNotes:notes,HumanizerDiff:diff,HumanizerFacts:facts,
    sessionStorage:st,location:{href:''},navigator:{clipboard:{async writeText(s){copied.push(s);}}},
    fetch:()=>new Promise(()=>{}),chrome:{tabs:{query:async()=>[]},storage:{local:{get:async()=>({})}}}};
  c.window=c; return {el,c,d,copied};
}
const read=f=>fs.readFileSync(f,'utf8');
function open(page,st) {
  const view=surface(st);
  if(page==='popup') {
    for(const f of ['common','popup'])vm.runInNewContext(read('extension/'+f+'.js'),view.c);
  } else {
    const src=read('site/'+page+'/index.html').match(/<script>([\s\S]*?)<\/script>/)[1];
    vm.runInNewContext(src,view.c);view.d.fire('DOMContentLoaded');
  }
  return view;
}
function pair(v,a,b){v.el('before').value=a;v.el('after').value=b;}
function compare(v){v.el('facts-form').fire('submit');}
async function run() {
  const [scenario]=process.argv.slice(1), st=store(), s=open('sverka',st);
  if(scenario==='draft') {
    const source='Исходный текст.', edit='    строчка кода  \n';
    pair(s,source,edit+'\n---\nУбрал повторы.');
    compare(s);await s.el('copy-clean').fire();
    assert.deepEqual(s.copied,[edit]); // indentation and the original blank-line boundary
    s.el('to-check').fire();assert.equal(s.c.location.href,'../check/');
    const c=open('check',st);assert.equal(c.el('text-input').value,edit);
    c.el('text-input').value=''; c.el('to-sverka').fire();
    assert.equal(c.c.location.href,'../sverka/');
    const back=open('sverka',st);assert.equal(back.el('before').value,source);assert.equal(back.el('after').value,'');
    back.el('to-check').fire();assert.equal(back.c.location.href,''); // no edit, keep the only source
    assert.deepEqual([...st.map],[['unrelated','sentinel']]);
  } else if(scenario==='quota') {
    pair(s,'До.','После.');
    st.failOn(3);s.el('to-check').fire();assert.equal(s.c.location.href,'');
    assert.deepEqual([...st.map],[['unrelated','sentinel']]); assert.equal(s.el('before').value,'До.');
    st.failOn(0);s.el('to-check').fire();
    const c=open('check',st);assert.equal(c.el('text-input').value,'После.');
    c.el('to-sverka').fire();const b=open('sverka',st);
    assert.equal(b.el('before').value,'До.');assert.equal(b.el('after').value,'После.');
    assert.deepEqual([...st.map],[['unrelated','sentinel']]);
  } else if(scenario==='directions') {
    const pop=open('popup',st);
    for(const [a,b,kind,label] of [
      ['Всегда откладывали «начать с понедельника»?','Всё откладывали на понедельник?','lost','Возможная потеря: цитата'],
      ['Директор одобрил план.','Директор сказал: «План хороший».','added','Возможное добавление: цитата']]) {
      const r=facts.compare(a,b);assert.ok(r.checks.some(x=>x.kind===kind&&x.what==='цитата'));
      pair(s,a,b);compare(s);assert.ok(s.el('fix-preview').textContent.includes(label));
      pop.el('source').value=a;pop.el('draft').value=b;pop.el('compare').fire();
      const out=pop.el('result').textContent;
      const checks=out.split('Проверить вручную:')[1].split('Служебные строки:')[0];
      assert.ok(checks.includes(label),out);
    }
    const source='На первом этапе в 2022 году проверили 11 деталей.\n\n'+
      'Второй этап в 2023 году проверили 12 деталей.\n\nТретий этап в 2024 году проверили 13 деталей.';
    pair(s,source,source.replace('Второй этап','Девятый этап'));compare(s);
    assert.ok(s.el('fix-preview').textContent.includes('изменён номер этапа: 2023: Второй этап → Девятый этап'));
  } else throw Error('Unknown case');
}
run().catch(e=>{console.error(e);process.exitCode=1;});
"""


class RelayC(unittest.TestCase):
    def require_node(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "preinstalled Node required for offline relay checks")
        return node

    def node(self, script, *args, data=b""):
        p = subprocess.run([self.require_node(), "-e", script, *map(str, args)], cwd=ROOT,
                           input=data, capture_output=True, timeout=40)
        self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8", "replace"))
        return p.stdout

    def test_public_clean_python(self):
        for name, source, expected, counts in clean_cases():
            with self.subTest(name=name):
                p = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", CLI, "-", "--json"],
                                   input=source.encode(), capture_output=True, timeout=30)
                self.assertEqual(p.returncode, int(bool(counts)), p.stderr)
                row = json.loads(p.stdout)
                self.assertEqual((row["text"], row["counts"]), (expected, counts))

    def test_public_clean_js(self):
        runner = """
        const f=require(process.argv[1]).cleanPaste, assert=require('node:assert/strict');
        for (const [name,src,want,counts] of JSON.parse(require('node:fs').readFileSync(0,'utf8'))) {
          const r=f(src); assert.equal(r.text,want,name);assert.deepEqual(r.counts,counts,name);
          assert.deepEqual(f(want).counts,{},name+' idempotence');
        }
        """
        self.node(runner, ENGINE, data=json.dumps(clean_cases()).encode("ascii"))

    def test_target_and_backup_bom_endian_crlf(self):
        cases = (("utf-8-sig", "utf-8", b""), ("utf-8-sig", "utf-8", codecs.BOM_UTF8),
                 ("utf-16", "utf-16-be", codecs.BOM_UTF16_BE), ("utf-16", "utf-16-le", codecs.BOM_UTF16_LE),
                 ("utf-32", "utf-32-be", codecs.BOM_UTF32_BE), ("utf-32", "utf-32-le", codecs.BOM_UTF32_LE))
        for cli_enc, fmt, mark in cases:
            with self.subTest(fmt=fmt, mark=mark), tempfile.TemporaryDirectory() as tmp:
                f = Path(tmp) / "text.txt"
                before = mark + "с\u200bлово\r\n".encode(fmt)
                wanted = mark + "слово\r\n".encode(fmt)
                f.write_bytes(before)
                cmd = [sys.executable, "-I", "-B", "-X", "utf8", CLI, f, "--encoding", cli_enc, "--in-place", "--json"]
                for rc in (1, 0):
                    p = subprocess.run(cmd, capture_output=True, timeout=30)
                    self.assertEqual(p.returncode, rc, p.stderr)
                    self.assertEqual(json.loads(p.stdout)["counts"], {"invisible": 1} if rc else {})
                self.assertEqual(f.read_bytes(), wanted)
                self.assertEqual(Path(str(f) + ".bak").read_bytes(), before)
                self.assertEqual(len(list(f.parent.iterdir())), 2)

    def test_editor_copy_round_trip_and_cleared_edit(self):
        self.node(JS_UI, "draft")

    def test_partial_storage_rollback_recovery(self):
        self.node(JS_UI, "quota")

    def test_actual_check_direction_distinct_from_errors_and_stage_label(self):
        self.node(JS_UI, "directions")


if __name__ == "__main__":
    unittest.main()
