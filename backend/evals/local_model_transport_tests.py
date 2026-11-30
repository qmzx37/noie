"""No external model or DB: protocol, budget and loopback boundary regression."""
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import httpx
from openai import OpenAI
import local_model_transport as transport
from resource_budget import create_model_response, model_budget_scope, ResourceBudgetExceeded

HTTP = httpx.Client


class Cases(unittest.TestCase):
    def setUp(self):
        self.requests = []
        self.headers = []
        self.finish = 'stop'
        self.message = {'role':'assistant','content':'{"ok":true}'}
        self.choices = 1
        self.http_status = 200
        self.body = {'model':'local-test', 'input':[{'role':'user','content':'synthetic text'}],
            'max_output_tokens':128, 'text':{'format':{'type':'json_schema','name':'synthetic',
                'description':'unchanged schema', 'strict':True,'schema':{'type':'object',
                    'properties':{'ok':{'type':'boolean'}},'required':['ok'],'additionalProperties':False}}}}
        self.client = OpenAI(api_key='synthetic-only', base_url='http://127.0.0.1:18361/v1', max_retries=0)
        def handle(request):
            self.requests.append(json.loads(request.content))
            self.headers.append(dict(request.headers))
            if self.http_status != 200:
                return httpx.Response(self.http_status,json={'error':{'message':'synthetic rejection'}},
                    headers={'Location':'https://external.invalid/v1/chat/completions'} if self.http_status==307 else {})
            return httpx.Response(200,json={'id':'synthetic','object':'chat.completion','created':0,'model':'local-test',
                'choices':[{'index':i,'message':self.message,'finish_reason':self.finish} for i in range(self.choices)],
                'usage':{'prompt_tokens':11,'completion_tokens':4,'total_tokens':15}})
        self.stack = self.enterContext(patch.dict(os.environ, NOIE_MODEL_TRANSPORT='local_chat_completions'))
        self.enterContext(patch.object(transport,'Client',side_effect=lambda **kw:HTTP(transport=httpx.MockTransport(handle),**kw)))
        self.addCleanup(self.client.close)

    def send(self, **changes):
        return create_model_response(self.client, **{**self.body, **changes})

    def test_full_schema_and_budget_preserved(self):
        with model_budget_scope() as budget:
            result=self.send()
            self.assertEqual((budget.calls,budget.output_tokens),(1,128))
        self.assertEqual(result.output_text,'{"ok":true}')
        self.assertEqual(result.usage.input_tokens,11)
        self.assertEqual(self.requests[0]['max_tokens'],128)
        self.assertEqual(self.requests[0]['messages'],self.body['input'])
        spec={k:v for k,v in self.body['text']['format'].items() if k!='type'}
        self.assertEqual(self.requests[0]['response_format']['json_schema'],spec)

    def test_remote_and_ambiguous_urls_rejected(self):
        for url in ('https://api.openai.com/v1','http://localhost/v1','http://192.168.1.1/v1',
                    'http://127.0.0.1/v2','http://user:secret@127.0.0.1/v1','http://127.0.0.1/v1?other=1'):
            with self.subTest(url=url), self.assertRaises(transport.LocalModelContractError):
                transport.create_local_chat_response(type('Client',(),{'base_url':url})(),**self.body)
        self.assertFalse(self.requests)

    def test_unsupported_contract_not_silently_dropped(self):
        for item in ({'reasoning':{'effort':'low'}},{'store':True},{'instructions':'hidden'},
                     {'temperature':0.5},{'tools':[{'type':'web_search'}]}):
            with self.subTest(item=item), self.assertRaises(ValueError):self.send(**item)
        self.assertFalse(self.requests)

    def test_message_roles_and_content_not_guessed(self):
        for value in ([{'role':'developer','content':'x'}],[{'role':'user','content':[{'type':'input_image'}]}],[],None):
            with self.subTest(value=value), self.assertRaises(transport.LocalModelContractError):self.send(input=value)
        self.assertFalse(self.requests)

    def test_schema_cannot_be_weakened(self):
        for spec in ({'type':'json_object'}, {'type':'json_schema','strict':False,'schema':{}},
                     {'type':'json_schema','strict':True,'name':'x','schema':{},'unknown':True}):
            with self.subTest(spec=spec), self.assertRaises(transport.LocalModelContractError):self.send(text={'format':spec})
        self.assertFalse(self.requests)

    def test_length_is_not_completed(self):
        self.finish='length'
        with self.assertRaises(ResourceBudgetExceeded):self.send()
        result=create_model_response(self.client,require_complete=False,**self.body)
        self.assertEqual(result.status,'incomplete')

    def test_http_failure_has_one_attempt_and_no_responses_fallback(self):
        self.http_status=400
        with self.assertRaises(Exception):self.send()
        self.assertEqual(len(self.requests),1)

    def test_no_implicit_transport_fallback(self):
        with patch.dict(os.environ,NOIE_MODEL_TRANSPORT='unknown'),self.assertRaises(ValueError):self.send()
        self.assertFalse(self.requests)

    def test_default_responses_path_unchanged(self):
        class Native:
            def create(inner,**kw):
                self.native=kw
                return type('Response',(),{'output_text':'native','status':'completed'})()
        client=type('Client',(),{'responses':Native()})()
        with patch.dict(os.environ,NOIE_MODEL_TRANSPORT='responses'):
            self.assertEqual(create_model_response(client,**self.body).output_text,'native')
        self.assertEqual(self.native,self.body)
        self.assertFalse(self.requests)

    def test_redirect_not_followed(self):
        self.http_status=307
        with self.assertRaises(Exception):self.send()
        self.assertEqual(len(self.requests),1)

    def test_plain_text_and_no_store(self):
        request={k:v for k,v in self.body.items() if k!='text'}
        create_model_response(self.client,**{**request,'input':'literal','store':False})
        self.assertEqual(self.requests[0]['messages'],[{'role':'user','content':'literal'}])
        self.assertFalse(self.requests[0]['store'])

    def test_failure_still_reserves_budget(self):
        self.http_status=400
        with model_budget_scope() as budget:
            with self.assertRaises(Exception):self.send()
            self.assertEqual((budget.calls,budget.output_tokens),(1,128))

    def test_reconsideration_limit_not_reset_by_transport(self):
        from resource_budget import reserve_reconsideration
        with model_budget_scope():
            self.assertTrue(reserve_reconsideration())
            self.send()
            self.assertFalse(reserve_reconsideration())

    def test_bad_schema_shape_rejected_before_network(self):
        for value in (None,[],{'format':None}):
            with self.subTest(value=value),self.assertRaises(transport.LocalModelContractError):self.send(text=value)
        self.assertFalse(self.requests)

    def test_original_credentials_and_headers_not_forwarded(self):
        self.client=self.client.with_options(api_key='synthetic-do-not-forward',organization='synthetic-org',
            project='synthetic-project',default_headers={'x-private-test':'synthetic-private'})
        self.send()
        self.assertEqual(self.headers[0]['authorization'],'Bearer noie-local-only')
        rendered=json.dumps(self.headers[0])
        for value in ('synthetic-do-not-forward','synthetic-org','synthetic-project','synthetic-private'):
            self.assertNotIn(value,rendered)

    def test_transport_client_has_no_proxy_redirect_or_retry(self):
        factory=transport.Client
        with patch.object(transport,'Client',wraps=factory) as configured:
            self.send()
        configured.assert_called_once_with(trust_env=False,follow_redirects=False,timeout=60.0)

    def test_non_text_and_non_assistant_results_rejected(self):
        for message in ({'role':'user','content':'x'},{'role':'assistant','content':None},
                        {'role':'assistant','content':'x','refusal':'no'},
                        {'role':'assistant','content':'x','tool_calls':[{'id':'x','type':'function','function':{'name':'x','arguments':'{}'}}]}):
            self.message=message
            with self.subTest(message=message),self.assertRaises(transport.LocalModelContractError):self.send()
        self.finish='tool_calls';self.message={'role':'assistant','content':'x'}
        with self.assertRaises(transport.LocalModelContractError):self.send()

    def test_multiple_choices_not_arbitrarily_selected(self):
        for count in (0,2):
            self.choices=count
            with self.subTest(count=count),self.assertRaises(transport.LocalModelContractError):self.send()


if __name__=='__main__':unittest.main(testRunner=unittest.TextTestRunner(stream=sys.stdout,verbosity=2))
