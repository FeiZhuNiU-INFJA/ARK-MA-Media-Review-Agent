"""Check the session boundary without an MA account: python3 video-review-base/test_pilot.py."""
import contextlib
import io
import json
import tempfile
import unittest
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import pilot


class SessionBoundary(unittest.TestCase):
    def test_reply_and_read_current_round(self):
        with patch.object(pilot,'req') as api,contextlib.redirect_stdout(io.StringIO()):
            pilot.reply('sesn-demo','请引用原文')
            api.assert_called_once_with('POST','sessions/sesn-demo/events',json={'events':[
                {'type':'user.message','content':[{'type':'text','text':'请引用原文'}]}]})
        old=[{'type':'user.message'}, {'type':'session.status_idle','stop_reason':{'type':'end_turn'}},
             {'type':'agent.message','content':[{'text':'旧回答'}]}]
        for new,expected in [([],None),([{'type':'agent.message','content':[{'text':'新回答'}]}],'新回答')]:
            pages=[{'status':'running'}, {'data':[{'id':'root'}]},
                   {'data':[{'type':'agent.message','session_thread_id':'child'}],'next_page':'next'},
                   {'data':new+old}]
            with patch.object(pilot,'req',side_effect=pages),contextlib.redirect_stdout(io.StringIO()) as output:
                pilot.result('sesn-demo')
            result=json.loads(output.getvalue())
            self.assertEqual(result['latest_main_message'],expected)
            self.assertIsNone(result['stop_reason'])

    def test_cli_storage_requires_pair(self):
        with patch.dict(os.environ,{},clear=True):
            self.assertIsNone(pilot.cli_storage())
            os.environ['REVIEW_TOS_BUCKET']='demo'
            with self.assertRaises(ValueError):pilot.cli_storage()
            os.environ['REVIEW_TOS_PREFIX']='reviews/'
            self.assertEqual(pilot.cli_storage(),{'bucket':'demo','prefix':'reviews/'})

    def test_optional_setup_then_enable_and_reuse(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'state.json'
            path.write_text(json.dumps(dict(environment='env',build='build',skill='sk',agent='ag')))
            def fake(method, endpoint, **kw):
                if endpoint=='environments/env/builds':return {'items':[]}
                if endpoint=='vaults':return {'id':'vault-fixture'}
                if endpoint=='vaults/vault-fixture/credentials':
                    self.assertEqual(kw['json']['auth']['secret_value'],'key-fixture')
                    return {'id':'cred-fixture'}
                self.fail(endpoint)
            with patch.dict(os.environ,{},clear=True),patch.object(pilot,'req',side_effect=fake) as req,contextlib.redirect_stdout(io.StringIO()):
                pilot.setup(path)
                self.assertNotIn('vault',json.loads(path.read_text()))
                os.environ['MEDIAKIT_API_KEY']='key-fixture'
                pilot.setup(path)
                state=json.loads(path.read_text())
                self.assertEqual((state['vault'],state['credential']),('vault-fixture','cred-fixture'))
                self.assertNotIn('key-fixture',path.read_text())
                del os.environ['MEDIAKIT_API_KEY']
                pilot.setup(path)
                self.assertEqual(json.loads(path.read_text()),state)
                self.assertEqual([c.args[1] for c in req.call_args_list if c.args[0]=='POST'],
                                 ['vaults','vaults/vault-fixture/credentials'])

    def test_only_files_upload_gets_long_timeout(self):
        with patch.dict(os.environ, ARK_API_KEY='fixture'), patch.object(pilot.requests,'request') as send:
            for method,path,seconds in [('POST','files',300),('GET','files/id',60),('POST','sessions',60)]:
                with self.subTest(method=method,path=path):
                    pilot.req(method,path)
                    self.assertEqual(send.call_args.kwargs['timeout'],seconds)

    def test_rejected_upload_logs_stage_and_safe_service_code(self):
        response=Mock(ok=False,status_code=403)
        response.json.return_value={'error':{'code':'AccessDenied','message':'private-response-marker'}}
        token=pilot.diag.trace.set('attempt-a')
        try:
            with self.assertLogs('review.trace',level='INFO') as logs, patch.dict(os.environ,ARK_API_KEY='secret-marker'), patch.object(pilot.requests,'request',return_value=response):
                with self.assertRaises(RuntimeError), pilot.diag.step('upload',slot='media'):
                    pilot.req('POST','files')
            text='\n'.join(logs.output)
            for expected in ('trace=attempt-a','stage=upload state=failed','slot=media','http=403 code=AccessDenied'):
                self.assertIn(expected,text)
            self.assertNotIn('marker',text)
        finally:
            pilot.diag.trace.reset(token)

    def request(self, rule_file=False, instruction=None, extra=None, cloud=False,image=False,local=False,private=False,wrong=False, source=None):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);state=p/'state.json';video=p/'input.mp4';rules=p/'rubric.md'
            state.write_text(json.dumps(dict(environment='env',agent='agent',version=1,skill='skill-base',skill_version='2',vault='vlt',credential='cred' if cloud else None,review_tos={'bucket':'private','prefix':'project/'})))
            video.write_bytes(b'test fixture');rules.write_text('rule')
            calls=[]
            def fake(method,path,**kw):
                calls.append((method,path,kw))
                if path.endswith('/builds'):return {'items':[{'status':'succeeded'}]}
                if path=='files':
                    location={}
                    if private:
                        self.assertEqual(kw['data']['tos[bucket]'],'private')
                        prefix=kw['data']['tos[prefix]'];self.assertTrue(prefix.startswith('project/inputs/'))
                        location={'tos':{'bucket':'wrong' if wrong else 'private','object_key':prefix+'source'}}
                    return {'id':'file-'+str(len(calls)),'status':'active',**location}
                if path=='sessions':return {'id':'session-fixture'}
                return {}
            args=SimpleNamespace(state=state,video=video,rules=rules if rule_file else None,
                instruction=instruction,scene_skill=extra,title='test')
            if image:
                args.image=p/'work.JPG';args.image.write_bytes(b'fixture');args.video=None
            if source:
                kind,ext,mime,payload=source
                src=p/('source'+ext);src.write_bytes(payload)
                setattr(args,kind,src);args.video=None
            args.local_system=local
            args.private_tos=private
            with patch.object(pilot,'req',fake),contextlib.redirect_stdout(io.StringIO()):pilot.run(args)
            if image:
                upload=next(kw['files']['file'] for _,path,kw in calls if path=='files')
                self.assertEqual(upload,('image.JPG',b'fixture','image/jpeg'))
            session=next(kw['json'] for _,path,kw in calls if path=='sessions')
            if source:
                uploaded=[kw['files']['file'] for _,path,kw in calls if path=='files']
                self.assertEqual(uploaded[0],(kind+ext,payload,mime))
            content=calls[-1][2]['json']['events'][0]['content']
            self.assertEqual([part['type'] for part in content], ['text'])
            for resource in session['resources']:
                self.assertTrue(resource['file_id'])
                self.assertIn('/mnt/session/uploads/'+resource['mount_path'],content[0]['text'])
            return session,content[0]['text']

    def test_private_tos_inputs_and_session_outputs(self):
        # The primary attachment and an optional rubric are separate resources.
        s,_=self.request(rule_file=True,private=True)
        self.assertNotIn('environment_id',s)
        self.assertEqual(s['environment']['config']['tos'],{'bucket':'private','prefix':'project/'})
        self.assertEqual(len(s['resources']),2)
        with self.assertRaisesRegex(RuntimeError,'location mismatch'):
            self.request(private=True,wrong=True)

    def test_audio_and_text_are_primary_even_with_a_rubric(self):
        import wave
        buf=io.BytesIO()
        with wave.open(buf,'wb') as audio:
            audio.setparams((1,2,8000,0,'NONE','not compressed'))
            audio.writeframes(bytes(1600))
        for source in [('audio','.wav','audio/wav',buf.getvalue()),
                       ('text','.txt','text/plain','待评正文'.encode()),
                       ('text','.md','text/markdown',b'# Essay')]:
            with self.subTest(kind=source[:2]):
                session,_=self.request(rule_file=True,private=True,source=source)
                self.assertEqual([r['mount_path'] for r in session['resources']],
                                 [source[0]+source[1],'rules.md'])

    def test_file_only_no_scene_skill_or_secret(self):
        s,m=self.request(rule_file=True)
        self.assertNotIn('vault_ids',s);self.assertEqual(s['agent'],dict(type='agent',id='agent',version=1))
        self.assertEqual([x['mount_path'] for x in s['resources']],['video.mp4','rules.md'])
        self.assertIn('rules.md',m)

    def test_prompt_only_cloud(self):
        s,m=self.request(instruction='A user rule',cloud=True)
        self.assertEqual(s['vault_ids'],['vlt']);self.assertEqual(len(s['resources']),1)
        self.assertTrue(m.startswith('A user rule'))

    def test_image_with_instruction_and_user_rubric(self):
        _,m=self.request(rule_file=True,image=True,instruction='给这个房型打分',private=True)
        for text in ('给这个房型打分','/mnt/session/uploads/image.JPG','/mnt/session/uploads/rules.md'):
            self.assertIn(text,m)

    def test_optional_skill_is_session_scoped_and_retains_tool_skill(self):
        s,_=self.request(extra='skill-extra@3')
        self.assertEqual(s['agent']['type'],'agent_with_overrides')
        self.assertEqual([x['skill_id'] for x in s['agent']['skills']],['skill-base','skill-extra'])
        self.assertNotIn('system',s['agent']);self.assertNotIn('tools',s['agent'])
        self.assertEqual([x['version'] for x in s['agent']['skills']],['2','3'])

    def test_local_method_and_scene_skill_compose_on_image_session(self):
        s,_=self.request(image=True,local=True,extra='skill-extra@3')
        self.assertEqual(s['agent']['system'],(pilot.HERE/'system.md').read_text())
        self.assertEqual(s['agent']['type'],'agent_with_overrides')
        self.assertEqual([x['skill_id'] for x in s['agent']['skills']],['skill-base','skill-extra'])
        self.assertEqual([x['mount_path'] for x in s['resources']],['image.JPG'])

if __name__=='__main__':unittest.main()
