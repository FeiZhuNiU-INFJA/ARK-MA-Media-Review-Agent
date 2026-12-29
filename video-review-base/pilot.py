"""Standalone MA pilot. No grading database, dashboard, callback or tool server.

python3 video-review-base/pilot.py setup --state /path/to/test-state.json
python3 video-review-base/pilot.py run --state ... --video ... --rules ...
Requires requests and ARK_API_KEY. MEDIAKIT_API_KEY is optional during setup.
"""
import argparse, json, os, time, uuid
from pathlib import Path
import requests
import re
import review_trace as diag

HERE=Path(__file__).resolve().parent
INPUT_TYPES = {
    'image': {'.jpg':'image/jpeg', '.jpeg':'image/jpeg', '.png':'image/png', '.webp':'image/webp'},
    'video': {'.mp4':'video/mp4'},
    'audio': {'.mp3':'audio/mpeg', '.wav':'audio/wav', '.m4a':'audio/mp4',
              '.ogg':'audio/ogg', '.opus':'audio/ogg', '.flac':'audio/flac'},
    'text': {'.txt':'text/plain', '.md':'text/markdown'},
}
def req(method,path,**kw):
    headers={"Authorization":"Bearer "+os.environ["ARK_API_KEY"],**kw.pop("headers",{})}
    timeout = 300 if (method, path) == ("POST", "files") else 60
    r=requests.request(method,'https://ark.cn-beijing.volces.com/api/v3/'+path,headers=headers,timeout=timeout,**kw)
    if not r.ok:
        # Credential-service errors need not include their raw request context.
        try:
            err=r.json().get("error",{})
        except (ValueError, AttributeError):
            err={}
        if not isinstance(err, dict):err={}
        code=str(err.get("code",""))
        diag.event("ark_response", method=method, endpoint=path.split('/')[0].split('?')[0],
                   http=r.status_code, code=code if re.fullmatch(r'[\w.-]{1,100}',code) else "unknown")
        detail="" if "/credentials" in path else str(err.get("message",""))[:700]
        raise RuntimeError(f"{method} {path} HTTP {r.status_code}: {err.get('code','')} {detail}")
    return r.json()
def setup(path):
    s=json.loads(path.read_text()) if path.exists() else {}
    def record(k,v):s[k]=v;path.write_text(json.dumps(s,indent=2));print(k,v,flush=True)
    if not s.get("environment"):
        cfg={"type":"cloud","template_id":"base","spec":"4x","networking":{"type":"unrestricted"},"build_script":(HERE/"environment/build.sh").read_text()}
        record("environment",req("POST","environments",json={"name":"video-evidence-cli-pilot","config":cfg})["id"])
    buildpath=f"environments/{s['environment']}/builds"
    if not s.get("build"):
        builds=req("GET",buildpath).get("items",[])
        b=next((x for x in builds if x["status"] in ("building","succeeded")),None)
        if not b:
            try:b=req("POST",buildpath,headers={"Idempotency-Key":str(uuid.uuid4())})
            except RuntimeError as err:
                if '409' not in str(err):raise
                b=next(x for x in req('GET',buildpath)['items'] if x['status'] in ('building','succeeded'))
        record("build",b["id"])
    key=os.environ.get("MEDIAKIT_API_KEY","").strip()
    if key and not s.get("credential"):
        if not s.get("vault"):
            record("vault",req("POST","vaults",json={"display_name":"video-evidence-mediakit-pilot"})['id'])
        auth=dict(type="environment_variable",secret_name="MEDIAKIT_API_KEY",secret_value=key,networking=dict(type="limited",allowed_hosts=["mediakit.cn-beijing.volces.com"]))
        record("credential",req("POST",f"vaults/{s['vault']}/credentials",json={"display_name":"MediaKit CLI pilot","auth":auth})['id'])
    if not s.get("skill"):
        sk=HERE.parent/'skills/video-media-evidence/SKILL.md'
        record("skill",req("POST","skills",files={'files':('SKILL.md',sk.read_bytes(),'text/markdown')})['id'])
    if not s.get("agent"):
        config={'name':'video-evidence-general-base','system':(HERE/'system.md').read_text(),'model':{'id':'doubao-seed-2-1-pro-260915','thinking':'enabled','reasoning_effort':'low'},'context_management':[{'type':'compaction','compact_threshold':786432}],'multiagent':{'type':'multiagent_20261001','subagents':{'type':'enabled','inline_agents':{'type':'enabled'}}},'skills':[{'type':'custom','skill_id':s['skill'],'version':'1'}],'tools':[{'type':'agent_toolset_20260916','default_config':{'enabled':True,'permission_policy':{'type':'always_allow'}}}]}
        agent=req("POST","agents",json=config);record("agent",agent['id']);record("version",agent['version'])
    print('builds:',[(x['status'],x.get('error_message','')[:500]) for x in req('GET',buildpath).get('items',[])],flush=True)
def review_content(prompt, resources, report_status=False):
    def mounted(r):
        path = r['mount_path']
        return path if path.startswith('/') else '/mnt/session/uploads/' + path
    text = prompt + '\n\n本次原素材已挂载：' + mounted(resources[0]) + '。请查看原件后评审。'
    if len(resources) > 1:
        text += '\n请先用 read 读取本次用户量表 ' + mounted(resources[1]) + '，按其维度、满分和计分规则评审，不另拟量表。'
    if report_status:
        text += ('\n正文后另起一行报告交付状态：已交付用户要求的评审结论才写 [[review:done]]；'
                 '缺素材、无法评分或仅有阶段性回复则写 [[review:incomplete]]。')
    return [{'type':'text','text':text}]

def run(args):
    s=json.loads(args.state.read_text());resources=[]
    storage=getattr(args,'cli_storage',None)
    private=getattr(args,'private_tos',False) or storage is not None
    upload_data={'purpose':'agent'}
    if private:
        storage=storage or s['review_tos']
        prefix=storage['prefix'].rstrip('/')+'/'
        input_prefix=prefix+'inputs/'+uuid.uuid4().hex+'/'
        upload_data.update({'tos[bucket]':storage['bucket'],'tos[prefix]':input_prefix})
    with diag.step("environment_ready"):
        builds=req('GET',f"environments/{s['environment']}/builds").get('items',[])
        if not any(b.get('status')=='succeeded' for b in builds):raise RuntimeError("Environment prebuild not ready")
    kind,media=next((k,getattr(args,k)) for k in INPUT_TYPES if getattr(args,k,None))
    mime=INPUT_TYPES[kind].get(media.suffix.lower())
    if not mime:raise ValueError(f"Unsupported {kind} format; expected {', '.join(INPUT_TYPES[kind])}")
    uploads=[(media,kind+media.suffix,mime)]
    if args.rules:
        ext=args.rules.suffix.lower()
        if ext not in INPUT_TYPES['text']:raise ValueError('Rules must be TXT or MD')
        uploads.append((args.rules,'rules'+ext,INPUT_TYPES['text'][ext]))
    for src,name,mime in uploads:
        slot="rules" if name.startswith("rules.") else "media"
        with diag.step("upload", slot=slot):
            f=req('POST','files',data=upload_data,files={'file':(name,src.read_bytes(),mime)})
        with diag.step("file_ready", slot=slot):
            for i in range(120):
                if f['status']=='active':break
                if i%15==0:diag.event("file_poll", slot=slot, poll=i+1,
                                       status=f['status'] if f['status'] in ('pending','processing','failed','error') else 'other')
                if f['status'] not in ('pending','processing'):raise RuntimeError(f['status'])
                time.sleep(1);f=req('GET','files/'+f['id'])
            if f['status']!='active':raise RuntimeError('file not ready')
        if private:
            with diag.step("storage_check", slot=slot):
                location=f.get('tos') or req('GET','files/'+f['id']).get('tos') or {}
                if location.get('bucket')!=storage['bucket'] or not location.get('object_key','').startswith(input_prefix):
                    raise RuntimeError('Private TOS input location mismatch')
        resources.append({'type':'file','file_id':f['id'],'mount_path':name})
    body={'agent':{'type':'agent','id':s['agent'],'version':s['version']},'environment_id':s['environment'],'resources':resources,'title':args.title}
    if private:
        body['environment']={'type':'environment_with_overrides','id':body.pop('environment_id'),
                             'config':{'type':'cloud','tos':{'bucket':storage['bucket'],'prefix':prefix}}}
    if getattr(args,'local_system',False):
        body['agent'].update(type='agent_with_overrides',system=(HERE/'system.md').read_text())
    extra=getattr(args,'scene_skill',None)
    if extra:
        sk,sep,version=extra.partition('@')
        if not sep or not sk.startswith('skill-') or not version.isdigit():raise ValueError('Use skill-id@version')
        body['agent'].update(type='agent_with_overrides',skills=[{'type':'custom','skill_id':i,'version':v} for i,v in [(s['skill'],s.get('skill_version','1')),(sk,version)]])
    if s.get('vault') and s.get('credential'):body['vault_ids']=[s['vault']]
    with diag.step("session_create"):
        sid=req('POST','sessions',json=body)['id'];print(sid,flush=True)
        diag.event("session_created", sid=sid)
    prompt=getattr(args,'instruction',None) or ('请根据上传的量表评审同目录原素材，自主安排工作，直接交付可核验的结果。' if args.rules else '请使用本次附加的场景 Skill 评审上传的原素材，自主安排工作，直接交付可核验的结果。')
    content=review_content(prompt,resources,report_status=getattr(args,'report_status',False))
    with diag.step("session_send", sid=sid):
        req('POST','sessions/'+sid+'/events',json={'events':[{'type':'user.message','content':content}]})
    return sid
def cli_storage():
    bucket=os.getenv('REVIEW_TOS_BUCKET','').strip()
    prefix=os.getenv('REVIEW_TOS_PREFIX','').strip()
    if not bucket and not prefix:return None
    if not bucket or not prefix or prefix.startswith('/'):
        raise ValueError('Set both REVIEW_TOS_BUCKET and REVIEW_TOS_PREFIX (no leading slash), or leave both empty')
    return {'bucket':bucket,'prefix':prefix}

def reply(sid, message):
    if not message.strip():raise ValueError('Message must not be empty')
    req('POST',f'sessions/{sid}/events',json={'events':[{'type':'user.message','content':[{'type':'text','text':message}]}]})
    print(sid,flush=True)

def result(sid):
    """Read only. Never treat an idle waiting thread as a completed review."""
    from urllib.parse import quote
    session=req('GET','sessions/'+sid)
    root=next(x for x in req('GET',f'sessions/{sid}/threads?limit=100')['data'] if not x.get('parent_thread_id'))
    message=terminal=None;page=''
    while True:
        r=req('GET',f'sessions/{sid}/events?order=desc&limit=100'+('&page='+quote(page,safe='') if page else ''))
        for event in r['data']:
            main=event.get('session_thread_id') in (None,root['id'])
            if main and event['type']=='user.message':break
            if main and event['type']=='agent.message' and message is None:message=event
            if event['type'].startswith('session.status_') and terminal is None:terminal=event
        else:
            page=r.get('next_page')
            if page:continue
        break
    print(json.dumps({'session':sid,'status':session['status'],'stop_reason':(terminal or {}).get('stop_reason'),'latest_main_message':None if not message else '\n'.join(x.get('text','') for x in message.get('content',[]))},ensure_ascii=False,indent=2))
if __name__=='__main__':
    ap=argparse.ArgumentParser();sub=ap.add_subparsers(dest='cmd',required=True)
    for cmd in ('setup','run'):
        parser=sub.add_parser(cmd);parser.add_argument('--state',default=HERE.parent/'.demo-state.json',type=Path)
        if cmd=='run':
            media=parser.add_mutually_exclusive_group(required=True)
            for kind,formats in INPUT_TYPES.items():
                media.add_argument('--'+kind,type=Path,help=', '.join(formats))
            parser.add_argument('--local-system',action='store_true',help='Use local system.md for this session only')
            parser.add_argument('--rules',type=Path);parser.add_argument('--instruction');parser.add_argument('--scene-skill',metavar='skill-id@version');parser.add_argument('--title',default='generic-video-evidence-pilot')
    q=sub.add_parser('result');q.add_argument('--session',required=True)
    q=sub.add_parser('reply');q.add_argument('--session',required=True);q.add_argument('--message',required=True)
    a=ap.parse_args()
    from dotenv import load_dotenv
    load_dotenv(HERE.parent/'.env',override=False,interpolate=False)
    if not os.getenv('ARK_API_KEY','').strip():ap.error('Set ARK_API_KEY in the environment or project .env')
    if a.cmd=='setup':setup(a.state)
    elif a.cmd=='run':
        if not any((a.rules,a.instruction,a.scene_skill)):ap.error('Provide a rules file, an instruction, or a scene skill')
        try:a.cli_storage=cli_storage()
        except ValueError as err:ap.error(str(err))
        run(a)
    elif a.cmd=='reply':reply(a.session,a.message)
    else:result(a.session)
