#!/usr/bin/env python3
"""Builds cadence.html (the Auto Cadence version of the dashboard) from index.html.

kalidycadence.com/social.html is a small loader (cadence_loader.html) that pulls cadence.html from this site
on every visit, so every dashboard change shows up in Auto Cadence automatically.

Differences from index.html:
  - sign-in: Auto Cadence's own Supabase login and access rules (marketing logins + owner only)
  - saving: reviews and comments are written to BOTH Auto Cadence (desk_docs) and the Kalidy Social database,
    so the GitHub page and the folder mover on vid1 see Cadence approvals; reads merge both (newest wins)
  - all post files (slides, downloads) load from kalidykia.github.io/kalidy-social
Run: python tools/make_cadence.py   (the GitHub Action runs it on every push)
"""
import pathlib, re, sys
root = pathlib.Path(__file__).resolve().parent.parent
s = (root / "index.html").read_text(encoding="utf-8")


def rep(a, b, count=1):
    global s
    n = s.count(a)
    if n != count: sys.exit(f"make_cadence: expected {count} of {a[:70]!r}, found {n}")
    s = s.replace(a, b)


def rep_re(pat, b):
    global s
    s2, n = re.subn(pat, lambda m: b, s, count=1, flags=re.S)
    if n != 1: sys.exit(f"make_cadence: pattern not found {pat[:70]!r}")
    s = s2


rep('<title>Kalidy Social</title>', '<!-- Kalidy Social, served from Auto Cadence: same sign-in and database. Built from index.html by tools/make_cadence.py - do not edit by hand. -->\n<title>Kalidy Social</title>')
rep('<p style="margin-top:0">Anyone with this page can review and mark posts. Changes are saved and shared.</p>',
    '<p style="margin-top:0">Reviews and comments save to Auto Cadence and are shared with its managers.</p>')
rep('  <p id="whoami"></p>', '  <p id="whoami"></p>\n  <p><a href="#" id="signOut" style="color:var(--rail-ink)">Sign out</a></p>')
rep('<script>\n{\nconst $=id=>', '<script src="config.js"></script>\n<script src="https://cdn.jsdelivr.net/npm/@supabase/supabase-js@2.117.3/dist/umd/supabase.js"></script>\n<script>\n{\nconst $=id=>')

# storage adapter: Cadence desk_docs + Kalidy Social mirror
rep_re(r"/\* Shared saving for the GitHub copy.*?\n  collection\(t\)\{return\{onSnapshot\(cb,err\)\{\(subs\[t\]=subs\[t\]\|\|\[\]\)\.push\(cb\);const go=\(\)=>pull\(t\)\.catch\(e=>err&&err\(e\)\);go\(\);setInterval\(go,8000\)\}\}\}\}\}",
"""/* Saving: Auto Cadence's sign-in and database (desk_docs), mirrored to the Kalidy Social database so the
   GitHub page and the server folder mover see the same approvals. Reads merge both; the newest change wins. */
const BASE='https://kalidykia.github.io/kalidy-social/';
const SBC=window.supabase.createClient(window.DESK_CONFIG.supabaseUrl,window.DESK_CONFIG.supabaseAnonKey,{auth:{persistSession:true,autoRefreshToken:true}});
const KS={url:'https://tselmkzuwacnkrtwvqcp.supabase.co',key:'sb_publishable_kUTA81-qhHzfMcHTC34Mgg_Bcbz8HV1'},KH={apikey:KS.key,'Content-Type':'application/json'};
const COLL={posts:'social_posts',comments:'social_comments'};
const stamp=d=>Date.parse(d&&(d.at||d.resolved_at||d.updated_at)||0)||0;
function supa(){const subs={};
 const pull=async t=>{const c=COLL[t],rows=[];for(let from=0;;from+=1000){const{data,error}=await SBC.from('desk_docs').select('path,data').eq('coll',c).order('path').range(from,from+999);if(error)throw error;rows.push(...data);if(data.length<1000)break}
  const m=new Map(rows.map(x=>[x.path.slice(c.length+1),x.data]));
  try{const r=await fetch(`${KS.url}/rest/v1/${t}?select=id,data`,{headers:KH,cache:'no-store'});if(r.ok)for(const x of await r.json()){const a=m.get(x.id);if(!a||stamp(x.data)>stamp(a))m.set(x.id,x.data)}}catch(e){}
  (subs[t]||[]).forEach(f=>f({docs:[...m].map(([id,d])=>({id,data:()=>d}))}))};
 return{doc(p){const[t,id]=p.split('/');return{async set(d){const c=COLL[t];const{error}=await SBC.from('desk_docs').upsert({path:c+'/'+id,coll:c,data:d,updated_at:new Date().toISOString()});if(error)throw error;
   fetch(`${KS.url}/rest/v1/${t}`,{method:'POST',headers:{...KH,Prefer:'resolution=merge-duplicates,return=minimal'},body:JSON.stringify({id,data:d})}).catch(()=>{});pull(t).catch(()=>{})}}},
  collection(t){return{onSnapshot(cb,err){(subs[t]=subs[t]||[]).push(cb);const go=()=>pull(t).catch(e=>err&&err(e));go();setInterval(go,8000)}}}}}""")

rep("'Comments and status changes save for everyone with this link. Updates show within about 10 seconds.':'Saving is unavailable in this view, so comments stay on this screen only.'",
    "'Comments and status changes save to Auto Cadence for every manager. Updates show within about 10 seconds.':'Saving is unavailable: sign in to Auto Cadence again.'")
rep("function needName(){me=($('myName').value||'').trim();if(!me)", "function needName(){if(me)return false;if(!me)")
rep("toast('That didn\\'t save: you may only have view access.')", "toast('That didn\\'t save. Sign in to Auto Cadence again and retry.')", count=3)

# loading: absolute file paths + sign-in gate
rep("Promise.all([fetch('posts.json',{cache:'no-store'}).then(r=>r.json()),fetch('log.json',{cache:'no-store'}).then(r=>r.json())]).then(([d,l])=>{data=d;log=l;view()})",
"""const abs=d=>{const fix=a=>Array.isArray(a)?a.map(x=>/^https?:/.test(x)?x:BASE+String(x).replace(/^\\.?\\//,'')):a;for(const p of d.posts||[]){p.slides=fix(p.slides);for(const v of p.versions||[]){v.slides=fix(v.slides);v.files=fix(v.files)}}return d};
const gate=async()=>{const{data:{session}}=await SBC.auth.getSession();if(!session){document.body.innerHTML='<div style="padding:40px;font:16px/1.5 var(--body)"><h1>Sign in to Auto Cadence</h1><p>Social content opens inside Auto Cadence once you are signed in.</p><p><a class="btn primary" href="/#marketing" target="_top">Go to Auto Cadence</a></p></div>';return false}
 try{const{data:n}=await SBC.rpc('desk_my_nick');if(n){document.body.innerHTML='<div style="padding:40px"><h1>No access</h1><p>Social content is for managers.</p></div>';return false}}catch(e){}
 const OWNER='ce552cec-c4fb-467b-968a-2db1e4d1b0e4';let mk=(session.user.app_metadata||{}).role==='marketing';if(!mk){try{const{data:x}=await SBC.rpc('desk_is_marketing');mk=x===true}catch(e){}}
 if(!mk&&session.user.id!==OWNER){document.body.innerHTML='<div style="padding:40px"><h1>No access</h1><p>Social content is open to Corey and the marketing logins only.</p></div>';return false}
 const u=session.user,m=u.user_metadata||{};me=(m.full_name||m.name||u.email.split('@')[0]).trim();return true};
const signedIn=gate();
$('signOut').addEventListener('click',async e=>{e.preventDefault();await SBC.auth.signOut();top.location.href='/'});
signedIn.then(ok=>ok&&Promise.all([fetch(BASE+'posts.json',{cache:'no-store'}).then(r=>r.json()),fetch(BASE+'log.json',{cache:'no-store'}).then(r=>r.json())]).then(([d,l])=>{data=abs(d);log=l;view()})""")
rep("{data=abs(d);log=l;view()}).catch(()=>{$('ovSub').textContent='The week could not be loaded. Reload the page to try again.'});",
    "{data=abs(d);log=l;view()}).catch(()=>{$('ovSub').textContent='The week could not be loaded. Reload the page to try again.'}));")
rep("try{$('myName').value=localStorage.getItem('kkName')||''}catch(e){}me=$('myName').value.trim()||null;",
    "if(!(await signedIn))return;$('myName').value=me;$('myName').closest('form').querySelector('label[for=myName]').hidden=true;$('myName').hidden=true;$('whoami').textContent='Signed in as '+me;")

# ---- Auto Cadence's own additions (Corey's site), kept so cadence.html is a drop-in for kalidycadence.com/social.html ----
# Build sheets view (nav link, section, styles, scripts) and "Auto Cadence is the record" for reviews.
X = root / "tools" / "cadence_extras"
rep('  <a href="#analytics">Analytics</a>', '  <a href="#builds">Build sheets</a>\n  <a href="#analytics">Analytics</a>')
rep('<section id="v-analytics" hidden>', (X / "builds_section.html").read_text(encoding="utf-8") + '<section id="v-analytics" hidden>')
rep("""/* Saving: Auto Cadence's sign-in and database (desk_docs), mirrored to the Kalidy Social database so the
   GitHub page and the server folder mover see the same approvals. Reads merge both; the newest change wins. */""",
"""/* Saving: Auto Cadence's sign-in and database (desk_docs), copied to the Kalidy Social database so the
   GitHub page and the server folder mover see Cadence approvals. Only Auto Cadence is read back. */""")
rep_re(r"  try\{const r=await fetch\(`\$\{KS\.url\}/rest/v1/\$\{t\}\?select=id,data`[^\n]*", "  // Auto Cadence is the record: reviews made on the open GitHub copy are not read back in")
rep("const known=['overview','week','day','analytics','boosts','log'];", "const known=['overview','week','day','builds','analytics','boosts','log'];")
rep("}\n</script>\n</body>", "}\n</script>\n" + (X / "builds_script.html").read_text(encoding="utf-8") + "</body>")
rep("const boImg=s=>s;", "const boImg=s=>/^https?:/.test(s)?s:BASE+s;")
rep("fetch('boosts.json?t='+Date.now(),{cache:'no-store'})", "fetch(BASE+'boosts.json?t='+Date.now(),{cache:'no-store'})")   # Budget & Boosts (2026-12-29)
(root / "cadence.html").write_text(s, encoding="utf-8")
print("cadence.html written", len(s))
