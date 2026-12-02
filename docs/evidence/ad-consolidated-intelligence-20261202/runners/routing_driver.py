from agent.schemas import OrchestratorMemoryContext
from agent.tool_gateway import create_tool_plan
from agent.tool_schemas import GatewayAction,ToolPlanRequest
from product_fixture import ProductFixture
def routing_component(uid,cid,frozen):
    fixture=ProductFixture(globals(),uid,cid);q=frozen['input'];mid=fixture.message(q)
    result=orchestrator.orchestrate_with_openai(q,[])
    plans=create_tool_plan(ToolPlanRequest(actions=[GatewayAction.model_validate(a.model_dump()) for a in result.actions])).plans
    ready=[p.model_dump(mode='json') for p in plans if p.tool_name in {'record_place_event','record_daily_trace'} and p.status=='ready']
    if ready:
        rows=fixture.post('/agent/actions/plan',dict(user_id=str(uid),conversation_id=str(cid),message_id=mid,plans=ready),201)
        for row in rows:fixture.apply(row)
    with factory() as db:
        places=[dict(place_name=p.place_name,kind=p.kind,preference=p.preference,occurred_at=p.occurred_at) for p in db.scalars(select(PlaceEvent).where(PlaceEvent.message_id==UUID(mid)))]
    expected=frozen['expected'];normalized=[dict(p,occurred_at=str(p['occurred_at']) if p['occurred_at'] else None) for p in places]
    actual_pass=(len(places)==1 and normalized[0]==expected) if expected else not places
    return dict(scope='Actual model routing, real product Gateway/Executor/store; not whole /chat',
        routing=result.model_dump(mode='json'),execution=fixture.log,rows=normalized,semantic_status='PASS' if actual_pass else 'FAIL',expected=expected)
for frozen in FROZEN['routing']:
    if boundary.STATE.get('halt'):break
    case_run(frozen,body=lambda uid,cid,f=frozen:routing_component(uid,cid,f),generations=1)
