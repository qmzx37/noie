import ast
OLD=R/'docs/evidence/ad-consolidated-intelligence-20261202'
sources=['backend/agent/activity_comparison.py','backend/agent/activity_question.py','backend/agent/task_order_suggest.py',
    'backend/agent/joint_judgment.py','backend/agent/lv4/recommendation_adapter.py','backend/agent/task_plan.py',
    'backend/agent/orchestrator.py','backend/agent/recommendation_context.py','backend/agent/lv4/critic_specialist.py',
    'backend/agent/lv4/recommendation_specialist.py','backend/lv4_production_service.py']
OUT['tested_source_sha256']={p:hashlib.sha256((R/p).read_bytes()).hexdigest() for p in sources}
frozen=json.loads((H/'RESIDUAL_FROZEN.json').read_text(encoding='utf8'))
if PHASE=='core':
    chosen={'IC01-original','IC02-original','ORDER-sufficient-contrast','ORDER-missing'}
elif PHASE=='memory':chosen={'IC01-decisive-prepare','IC01-decisive-start'}
elif PHASE=='verify':chosen={'IC02-original'}
elif PHASE=='domains':
    from product_fixture import ProductFixture
    os.environ.update(NOIE_ACTIVITY_RECORDER_ENABLED='true',NOIE_OBJECT_MENTION_ENABLED='true',NOIE_OBJECT_IDENTITY_ENABLED='true')
    tree=ast.parse((OLD/'runners/domains_driver.py').read_text(encoding='utf8'))
    node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='domain')
    exec(compile(ast.Module(body=[node],type_ignores=[]),'<previous exact approved product fixture setup>','exec'),globals())
    chosen={'owned-vs-desired','revoked-source-followup','corrected-place-purpose-experience'}
else:chosen=set()
for f in frozen['cases']:
    if f['id'] not in chosen or boundary.STATE.get('halt'):continue
    case_run(f,body=(lambda uid,cid,case=f:domain(uid,cid,case)) if PHASE=='domains' else None,generations=10)
save()
