"""Public regressions for R-PASTE, R-SITE-FACTS, R-NOTES-NOT-TEXT and R-RC-DISTRIBUTION.adapters.

The Node fixtures exercise the shipped event handlers with synthetic DOM/storage
objects. They do not test browser grants, native selection or visual layout.
"""
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


class InPlaceReview(unittest.TestCase):
    def test_save_during_last_read_is_not_replaced(self):
        spec = importlib.util.spec_from_file_location(
            'astra_clean', ROOT / 'skills/humanizer-ru/scripts/clean_paste.py')
        cleaner = importlib.util.module_from_spec(spec)
        with tempfile.TemporaryDirectory(dir=ROOT / 'tests') as tmp:
            path = Path(tmp) / 'текст.txt'
            backup = path.with_suffix('.txt.bak')
            initial = 'До\u200bм\r\n'.encode()
            newer = 'Ручное сохранение.\r\n'.encode()
            path.write_bytes(initial)
            fdopen = os.fdopen
            saves = []

            @contextlib.contextmanager
            def concurrent_save(*args, **kwargs):
                with fdopen(*args, **kwargs) as stream:
                    yield stream
                    # The verifier has read the original bytes but is still in its with block.
                    if backup.exists() and not saves:
                        saves.append(path.write_bytes(newer))

            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                spec.loader.exec_module(cleaner)
                with patch.object(cleaner.os, 'fdopen', concurrent_save):
                    rc = cleaner.main([str(path), '--in-place'])
            self.assertEqual(saves, [len(newer)])
            self.assertEqual(rc, 2)
            self.assertEqual(path.read_bytes(), newer)
            self.assertEqual(backup.read_bytes(), initial)
            self.assertEqual(set(path.parent.iterdir()), {path, backup})


JS = r"""
const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
const diff = require('./site/sverka/diff.js'), notes = require('./site/sverka/notes.js');
const read = file => fs.readFileSync(file, 'utf8');
function element() {
  const listeners = {};
  return {value:'', textContent:'', dataset:{}, children:[], isConnected:true,
    addEventListener(type, fn) { listeners[type] = fn; }, fire(type='click') { return listeners[type](); },
    classList:{add(){}, toggle(){}}, focus(){}, removeAttribute(){}, setAttribute(){},
    append(...children){this.children.push(...children);}, attachShadow:element, setSelectionRange(){} };
}
function surface() {
  const nodes = new Map();
  const get = id => { if (!nodes.has(id)) nodes.set(id, element()); return nodes.get(id); };
  const document = Object.assign(element(), {getElementById:get, documentElement:element(), createElement:element});
  const ctx = {document, location:{href:''}};
  ctx.window = ctx;
  return {ctx, get};
}
const data = new Map();
const storage = {getItem:k=>data.get(k), removeItem:k=>data.delete(k), setItem:(k,v)=>data.set(k,v)};
function studio(name) {
  const {ctx, get} = surface();
  // Handoffs and demo/restore are available even while rule and prompt loads are pending.
  Object.assign(ctx, {sessionStorage:storage, HumanizerNotes:notes, HumanizerDiff:diff, fetch:()=>new Promise(()=>{})});
  const html = read('site/'+name+'/index.html');
  vm.runInNewContext(html.match(/<script>([\s\S]*?)<\/script>/)[1], ctx);
  ctx.document.fire('DOMContentLoaded');
  get.location = ctx.location;
  return get;
}
function pair(before='Мой исходник', after='Моя правка') {
  const get = studio('sverka');
  get('before').value = before; get('after').value = after;
  return get;
}
function extension(ctx, scripts) {
  ctx.chrome = {storage:{local:{get:async()=>({})}}, tabs:{query:async()=>[]},
    runtime:{id:'fixture', onMessage:{addListener(fn){ctx.listener=fn;}}}};
  ctx.RuSlop = require('./site/check/engine.js');
  for (const file of ['common', ...scripts]) vm.runInNewContext(read('extension/'+file+'.js'), ctx);
}
"""


class ConsumerReview(unittest.TestCase):
    def node(self, case):
        if not shutil.which('node'):
            if os.environ.get('REQUIRE_NODE') == '1':
                self.fail('REQUIRE_NODE=1 but node is missing')
            self.skipTest('node is not installed')
        proc = subprocess.run(['node', '-e', JS + case], cwd=ROOT, capture_output=True,
                              encoding='utf-8', timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_sentence_moves_do_not_drop_prefixes_at_inside_dots(self):
        self.node(r"""
        for (const [x,y] of [['Цена 10.50 руб.', 'Цена 20.50 руб.'],
                             ['Ссылка https://site.ru/a.', 'Ссылка https://demo.ru/a.']]) {
          const b = x+' Срок остался тем же.', a = 'Срок остался тем же. '+y;
          const d = diff.diffTexts(b,a);
          assert.equal(diff.reconstructBefore(d),b); assert.equal(diff.reconstructAfter(d),a);
        }
        """)

    def test_raw_notes_keep_original_line_endings(self):
        self.node(r"""
        const edit='  Сумма 20 рублей.\r\n', tail='\r\n---\r\nУбрал канцеляризмы.\r\n';
        const s=diff.splitRawNotes(edit+tail,edit,notes);
        assert.equal(s.cleanEdit,'Сумма 20 рублей.'); assert.equal(s.rawEdit,edit);
        assert.equal(s.rawExcluded,tail); assert.equal(s.rawAnswer,edit+tail);
        assert.equal(diff.splitRawNotes('А\rБ','',notes).rawEdit,'А\rБ');
        """)

    def test_repeat_demo_keeps_user_draft(self):
        self.node(r"""
        const f=pair(); f('demo-pair').fire(); f('demo-pair').fire(); f('restore-draft').fire();
        assert.equal(f('before').value,'Мой исходник'); assert.equal(f('after').value,'Моя правка');
        """)

    def test_undo_example_restores_both_roles(self):
        self.node(r"""
        pair()('to-check').fire(); const c=studio('check');
        c('demo-button').fire(); c('confirm-demo-replace').fire(); c('demo-button').fire();
        assert.equal(c('undo-clean').hidden,false); c('undo-clean').fire();
        assert.equal(c('text-input').value,'Моя правка'); c('to-sverka').fire();
        const f=studio('sverka');
        assert.equal(f('before').value,'Мой исходник'); assert.equal(f('after').value,'Моя правка');
        """)

    def test_auto_score_limit_is_not_a_transfer_limit(self):
        self.node(r"""
        const source='я'.repeat(100001); pair(source)('to-check').fire();
        const c=studio('check'); assert.equal(c('text-input').value,'Моя правка');
        c('to-sverka').fire(); const f=studio('sverka');
        assert.equal(f('before').value.length,source.length); assert.ok(f('before').value===source);
        assert.equal(f('after').value,'Моя правка'); assert.equal(data.size,0);
        """)

    def test_no_partial_text_after_quota_failure(self):
        self.node(r"""
        const c=pair(); c('to-check').fire(); const style=studio('check');
        data.set('other','keep');
        storage.setItem=(k,v)=>{ if(data.size===2) throw Error('QuotaExceededError'); data.set(k,v); };
        const leftovers=[];
        for(const [page,button] of [[pair(),'to-check'],[style,'to-sverka']]) {
          page(button).fire(); assert.equal(page.location.href,'');
          assert.equal(data.get('other'),'keep'); leftovers.push([...data.keys()]);
          data.clear(); data.set('other','keep');
        }
        assert.deepEqual(leftovers,[['other'],['other']]);
        """)

    def test_excluded_notes_are_not_sent_as_the_edit(self):
        self.node(r"""
        const answer='---\nУбрал канцеляризмы.';
        assert.equal(notes.splitNotes(answer,'Текст.')[0],'');
        const f=pair('Текст.',answer); f('to-check').fire();
        assert.equal(data.size,0); assert.equal(f.location.href,'');
        """)

    def test_popup_tells_missing_and_added_amounts_apart(self):
        self.node(r"""
        const {ctx,get}=surface(); ctx.HumanizerFacts=require('./site/check/facts.js');
        extension(ctx,['popup']);
        function report(a,b) {
          get('source').value=a; get('draft').value=b; get('compare').fire();
          return get('result').textContent;
        }
        const a='Вчера заплатили 125 рублей.', b='Вчера заплатили.';
        assert.match(report(a,b),/потер[^\n]*125 рублей/i);
        assert.match(report(b,a),/(появ|добав)[^\n]*125 рублей/i);
        """)

    def test_contenteditable_requires_exact_raw_range_before_apply(self):
        self.node(r"""
        async function canApply(raw) {
          const {ctx}=surface(), d=ctx.document, host=element(), buttons=[];
          const selected='до мо\u200bре', node={nodeType:3, data:raw, parentElement:host};
          Object.assign(host,{isContentEditable:true, contains:n=>n===node, closest:()=>null});
          Object.assign(d,{activeElement:host, body:element(), hasFocus:()=>true,
            createElement(tag){ const el=element(); if(tag==='button') buttons.push(el); return el; }});
          const range={startContainer:node,endContainer:node,startOffset:0,endOffset:raw.length};
          Object.assign(ctx,{Node:{TEXT_NODE:3},HTMLInputElement:class{},HTMLTextAreaElement:class{},
            AbortController, CSSStyleSheet:class{replaceSync(){}}, addEventListener(){},
            MutationObserver:class{observe(){} takeRecords(){return [];}},
            getSelection:()=>({rangeCount:1,toString:()=>selected,getRangeAt:()=>range})});
          extension(ctx,['transaction','content']);
          const ok=await new Promise(resolve=>ctx.listener({kind:'begin',token:'t',action:'clean',selected},
            {id:'fixture'},resolve));
          assert.equal(ok,true);
          return buttons.some(b=>b.textContent==='Применить к выделению' && !b.disabled);
        }
        (async()=>{
          assert.equal(await canApply('до мо\u200bре'),true);
          // Rendered selection can collapse two spaces that replaceData would actually remove.
          assert.equal(await canApply('до  мо\u200bре'),false);
        })().catch(e=>{console.error(e);process.exitCode=1;});
        """)
