"""Static package checks and Node tests. Browser acceptance is separate (extension/README.md)."""
import importlib.util
import json
import os
from html.parser import HTMLParser
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("extension_builder", ROOT/"scripts"/"build_extension.py")
builder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(builder)
SHELL = {"background.js","content.js","common.js","transaction.js","popup.html","popup.js",
         "options.html","options.js","ui.css","manifest.json"}
PERMS = {"contextMenus","activeTab","scripting","storage","clipboardWrite"}


class Refs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.refs = []
        self.ids = []
        self.inline = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if tag == "script" and not attrs.get("src"):
            self.inline.append(tag)
        self.inline.extend(k for k in attrs if k.startswith("on"))
        self.refs.extend(attrs[k] for k in ("src","href") if k in attrs)


class ExtensionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.base = Path(tmp.name).resolve()
        cls.out = cls.base/"a"/"extension"
        builder.build(ROOT,cls.out)

    def test_packages_match_accepted_inputs(self):
        wanted = SHELL | {"engine.js","rules.json","facts.js"} | {f"icons/{n}.png" for n in (16,32,48,128)}
        site = ROOT/"site"/"check"
        if (site/"facts_data.json").exists():
            wanted.add("facts_data.json")
        for browser in ["chrome","firefox"]:
            with self.subTest(browser=browser), ZipFile(self.out.parent/f"humanizer-ru-extension-{browser}.zip") as z:
                self.assertEqual(z.namelist(),sorted(wanted))
                self.assertIsNone(z.testzip())
                for name in sorted(wanted - {"manifest.json"}):
                    self.assertEqual(z.read(name),(self.out/name).read_bytes())
                for name in wanted & {"engine.js","facts.js","rules.json","facts_data.json"}:
                    self.assertEqual(z.read(name),(site/name).read_bytes())
                m = json.loads(z.read("manifest.json"))
                self.assertEqual(m["manifest_version"],3)
                self.assertEqual(set(m["permissions"]),PERMS)
                for key in ["host_permissions","optional_host_permissions","content_scripts","web_accessible_resources","externally_connectable"]:
                    self.assertNotIn(key,m)
                self.assertNotIn("<all_urls>",str(m))
                self.assertEqual(m["version"],builder.version((ROOT/"skills"/"humanizer-ru"/"SKILL.md").read_bytes()))
                csp = m["content_security_policy"]["extension_pages"]
                self.assertIn("script-src 'self'",csp)
                self.assertIn("connect-src 'self'",csp)
                self.assertNotIn("unsafe-",csp)
                if browser == "firefox":
                    self.assertEqual(m["background"],{"scripts":["background.js"]})
                    self.assertTrue(m["browser_specific_settings"]["gecko"]["id"])
                else:
                    self.assertEqual(m["background"],{"service_worker":"background.js"})
                    self.assertEqual(z.read("manifest.json"),(self.out/"manifest.json").read_bytes())
                for n,p in m["icons"].items():
                    self.assertEqual(struct.unpack(">II",z.read(p)[16:24]),(int(n),int(n)))
                for page in [m["action"]["default_popup"],m["options_ui"]["page"]]:
                    parser = Refs()
                    parser.feed(z.read(page).decode())
                    self.assertFalse(parser.inline)
                    self.assertEqual(len(parser.ids),len(set(parser.ids)))
                    self.assertLessEqual(set(parser.refs),wanted)
                for name in wanted:
                    if name.endswith((".js",".html",".json",".css")):
                        body = z.read(name).decode()
                        domains = re.findall(r"https?://([A-Za-z0-9.-]+\.[A-Za-z]{2,})(?=[/:\s'\"?#]|$)",body)
                        self.assertLessEqual(set(domains),{"vladimir-human.github.io"},name)

    def test_build_is_repeatable_and_rejects_stale_unpack(self):
        temp = self.base/"b"/"extension"
        builder.build(ROOT,temp)
        for kind in ("chrome","firefox"):
            name = f"humanizer-ru-extension-{kind}.zip"
            self.assertEqual((self.out.parent/name).read_bytes(),(temp.parent/name).read_bytes())
        stray = temp/"user-file"
        stray.write_text("keep",encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"unrecognised"):
            builder.build(ROOT,temp)
        self.assertEqual(stray.read_text(encoding="utf-8"),"keep")

    def test_source_tree_owns_only_shell(self):
        names = {p.name for p in (ROOT/"extension").rglob("*")}
        self.assertFalse(names & {"engine.js","facts.js","rules.json","facts_data.json"})

    def node(self,*args):
        exe = shutil.which("node")
        self.assertTrue(exe,"Node.js is required for the release gate; not a skip")
        r = subprocess.run([exe,*map(str,args)],cwd=self.out,timeout=90,capture_output=True)
        self.assertEqual(r.returncode,0,r.stderr.decode(errors="replace"))

    def test_javascript_and_real_engines(self):
        for path in sorted(self.out.glob("*.js")):
            self.node("--check",path)
        self.node("-e",r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const ctx = vm.createContext({TextDecoder, TextEncoder, URL}); vm.runInContext('globalThis.window=globalThis',ctx);
for(const file of ['engine.js','facts.js','common.js']){
  vm.runInContext(fs.readFileSync(file,'utf8'),ctx,{filename:file});
}
const ruleText = fs.readFileSync('rules.json','utf8');
ctx.ruleText=ruleText;
const answer=vm.runInContext(`(() => {
  const ui=HumanizerUI, opt=ui.settings({});
  const report=ui.style("Редактор согласовал текст.",JSON.parse(ruleText),opt);
  const facts=ui.facts(globalThis);
  const same=facts.compare("Цена 120 рублей.","Цена 120 рублей.");
  const change=facts.compare("Цена 120 рублей.","Цена 850 рублей.");
  return {report, clean:ui.clean("мо\\u200bре").text, same:same.errors, change:change.errors};
})()`,ctx);
assert.ok(answer.report.text.includes("авторстве"));
assert.equal(answer.clean,"море"); assert.equal(answer.same.length,0); assert.ok(answer.change.length>0);
""")

    def test_popup_privacy_marker_is_not_part_of_the_cleaned_word(self):
        # This is the packaged real cleaner, not a browser or a mocked cleanup response.
        self.node("-e",r"""
const assert=require('node:assert/strict'), engine=require('./engine.js');
const dirty='мо\u200bре', clean='море', marker='private-0a';
const joined=engine.cleanPaste(marker+dirty);
assert.notEqual(joined.text,marker+clean);
assert.equal(joined.text,'private-0\u0430'+clean);  // legitimate homoglyph normalization
assert.equal(joined.counts.homoglyph,1);
for (const suffix of '0123456789abcdef') {
  const prefix='private-0'+suffix+' ';
  const result=engine.cleanPaste(prefix+dirty);
  assert.equal(result.text,prefix+clean);
  assert.deepEqual(result.counts,{invisible:1});
}
""")

    def test_transaction_confirmation_revision_cancel_and_undo(self):
        self.node("-e",r"""
const assert=require('node:assert/strict');
require('./transaction.js');
const src='с\u200bлово', dst='слово';
function setup(){
 let field='до '+src+' после', revision=0, selected=true, tab=true, n=0;
 let gate=async()=>tab, before=()=>true;
 const old=field, clean='до '+dst+' после';
 const surface={
  valid:u=>selected && revision===(u?1:0) && field===(u?clean:old),
  before:u=>before(u),
  write:u=>{field=u?old:clean; revision++; n++;return true}
 };
 const make=(s=src)=>HumanizerTransaction.create(surface,s,dst,()=>gate());
 return {make,get n(){return n},get field(){return field},old,clean,
  change(){field+='!'; revision++},deselect(){selected=false},switch(){tab=false},
  gate(f){gate=f},before(f){before=f}};
}
(async()=>{
 let x=setup(),t=x.make(); assert.equal(x.n,0); assert.equal(await t.apply(),'applied');
 assert.equal(x.field,x.clean); assert.equal(await t.apply(),'unavailable');
 assert.equal(await t.undo(),'undone'); assert.equal(x.field,x.old); assert.equal(x.n,2);
 for(const f of ['change','deselect','switch']){
  x=setup(); t=x.make(); x[f](); const at=x.field;
  assert.equal(await t.apply(),'stale'); assert.equal(x.field,at); assert.equal(x.n,0);
 }
 x=setup(); t=x.make(''); assert.equal(await t.apply(),'unchanged');assert.equal(x.n,0);
 x=setup(); t=x.make(); t.cancel(); assert.equal(await t.apply(),'unavailable');assert.equal(x.n,0);
 x=setup(); t=x.make(); let resolve; x.gate(()=>new Promise(r=>resolve=r));
 const pending=t.apply(); assert.equal(await t.apply(),'unavailable'); t.cancel();
 resolve(true);assert.equal(await pending,'stale');assert.equal(x.n,0);
 x=setup(); t=x.make(); x.before(()=>{x.change();return true});
 assert.equal(await t.apply(),'stale'); assert.equal(x.n,0);
 x=setup(); t=x.make(); x.before(()=>false);assert.equal(await t.apply(),'stale');assert.equal(x.n,0);
 x=setup(); t=x.make(); await t.apply();x.change();const edited=x.field;
 assert.equal(await t.undo(),'stale');assert.equal(x.field,edited);assert.equal(x.n,1);
})().catch(e=>{console.error(e);process.exitCode=1});
""")

    @unittest.skipUnless(os.environ.get("HUMANIZER_EXTENSION_DOM") == "1",
                         "Opt-in: installed Playwright and a local Chromium; not a packaged-extension install test")
    def test_real_dom_with_mocked_extension_transport(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            options = {"headless": True}
            if os.environ.get("HUMANIZER_CHROMIUM"):
                options["executable_path"] = os.environ["HUMANIZER_CHROMIUM"]
            browser = pw.chromium.launch(**options)
            try:
                page = browser.new_page()
                network = []
                def deny(route):
                    network.append(route.request.url)
                    route.abort()
                page.route("**/*",deny)
                page.set_content('<textarea id="field"></textarea><div id="rich" contenteditable="true"></div>')
                page.evaluate("""() => {
                  window.guardOK = true;
                  window.browser = {runtime:{id:"test",onMessage:{addListener(f){window.beginMsg=f}},
                    sendMessage:async m=>({ok:m.kind==="drop" || window.guardOK})},
                    storage:{local:{get:async()=>({})}}};
                  window.begin=(txt)=>new Promise(done=>window.beginMsg({
                    kind:"begin",token:"test",action:"clean",selected:txt
                  },{id:"test"},done));
                }""")
                for f in ["engine.js","common.js","transaction.js","content.js"]:
                    page.add_script_tag(path=str(self.out/f))
                field = page.locator("#field")
                src = "мо\u200bре"
                def prepare():
                    field.evaluate("""(el,src)=>{el.value="до "+src+" после";el.focus();
                        el.setSelectionRange(3,3+src.length);}""",src)
                    self.assertTrue(page.evaluate("(src)=>window.begin(src)",src))
                def press(key):
                    page.keyboard.press("Control+Alt+"+key)
                prepare()
                self.assertIn(src,field.input_value())
                press("Enter")
                self.assertEqual(field.input_value(),"до море после")
                press("Backspace")
                self.assertEqual(field.input_value(),"до "+src+" после")
                prepare()
                field.evaluate("""el=>{el.value+="!";el.dispatchEvent(new Event("input",{bubbles:true}));}""")
                press("Enter")
                self.assertEqual(field.input_value(),"до "+src+" после!")
                prepare()
                page.evaluate("window.guardOK=false");press("Enter");page.evaluate("window.guardOK=true")
                self.assertEqual(field.input_value(),"до "+src+" после")
                prepare();page.keyboard.press("Escape");press("Enter")
                self.assertEqual(field.input_value(),"до "+src+" после")
                self.assertTrue(page.evaluate('window.begin("")'));press("Enter")
                self.assertEqual(field.input_value(),"до "+src+" после")
                # An editable paragraph is represented by one live Text node. Preserve its markup.
                self.assertTrue(page.evaluate("""async src=>{
                  const rich=document.querySelector("#rich");rich.innerHTML="<b></b>";
                  const bold=rich.firstChild;bold.textContent=src;rich.focus();
                  const r=document.createRange();r.setStart(bold.firstChild,0);
                  r.setEnd(bold.firstChild,src.length);getSelection().removeAllRanges();getSelection().addRange(r);
                  return window.begin(src);
                }""",src))
                press("Enter")
                self.assertEqual(page.locator("#rich").inner_html(),"<b>море</b>")
                press("Backspace")
                self.assertEqual(page.locator("#rich").inner_html(),"<b>"+src+"</b>")
                self.assertEqual(network,[])
            finally:
                browser.close()

    def test_background_uses_sender_binding_and_revokes_tab_switch(self):
        self.node("-e",r"""
const vm=require('vm'), fs=require('fs'), assert=require('node:assert/strict');
function event(){return {addListener(fn){this.fire=fn}}}
let message;const onClicked=event(), onMessage=event(), onActivated=event(), onFocusChanged=event();
const onUpdated=event(), windows={get:async()=>({focused:true}),onFocusChanged};
const tabs={onActivated,onUpdated,onRemoved:event(),query:async()=>[{id:5}],
  sendMessage:async(id,m,opt)=>{assert.equal(id,5);assert.deepEqual([...Object.values(opt)],[3]);message=m}};
const chrome={windows,tabs,scripting:{executeScript:async()=>{}},
 action:{setBadgeText:async()=>{}},contextMenus:{onClicked},
 runtime:{id:'ext',onMessage,onInstalled:event()},storage:{onChanged:event()}};
vm.runInNewContext(fs.readFileSync('background.js','utf8'),{chrome,crypto:require('node:crypto').webcrypto});
const sender={id:'ext',frameId:3,tab:{id:5,windowId:7}};
const reply=(s,m)=>new Promise(r=>{const keep=onMessage.fire(m,s,r);if(!keep)r(null)});
async function start(){
 message=null;onClicked.fire({menuItemId:'clean',selectionText:'абзац',frameId:3},sender.tab);
 await new Promise(r=>setImmediate(r));assert.equal(message.action,'clean');
 return {kind:'guard',token:message.token};
}
(async()=>{
 let m=await start();assert.equal((await reply(sender,m)).ok,true);
 assert.equal((await reply({...sender,frameId:0},m)).ok,false);
 assert.equal((await reply(sender,{...m,token:'old'})).ok,false);
 onActivated.fire({windowId:7,tabId:6});onActivated.fire({windowId:7,tabId:5});
 assert.equal((await reply(sender,m)).ok,false);
 m=await start();onFocusChanged.fire(8);assert.equal((await reply(sender,m)).ok,false);
 m=await start();onUpdated.fire(5,{status:'loading'});assert.equal((await reply(sender,m)).ok,false);
 m=await start();await reply(sender,{...m,kind:'drop'});assert.equal((await reply(sender,m)).ok,false);
})().catch(e=>{console.error(e);process.exitCode=1});
""")


if __name__ == "__main__":
    unittest.main()
