"""Typed API facade over the same handlers used by the temporary legacy UI.

Routes are registered explicitly; no runtime route replacement, HTML injection,
or browser fetch interception is needed by a v1 client.
"""
import json
import re
from functools import wraps
from flask import jsonify, request, g
from pydantic import ValidationError
from . import contracts as c

# Shared handlers dispatch to application services. This table is also the
# authoritative route contract, rather than an independently maintained spec.
REQUESTS={
    'sign_in':c.Login,'redeem':c.Redeem,'sign_out':c.Empty,'preferences':c.Selection,
    'credential':c.Credential,'new_invite':c.Invite,'user_update':c.AccountUpdate,
    'admin_profiles':c.Providers,'tables':c.RoomCreate,'join':c.Join,'presence':c.Presence,
    'command':c.Command,'table_analysis':c.AnalysisRequest,'create_coach':c.CoachCreate,
    'coach_message':c.CoachMessage,'cancel':c.Empty,
    'rotate_invite':c.Empty,'replay_analyze':c.ReplayAnalysis,
    'arena_api.sim_init':c.ScenarioInit,'arena_api.sim_init_custom':c.CustomInit,
    'arena_api.sim_state':c.SimId,'arena_api.sim_step':c.SimStep,
    'arena_api.sim_analyze':c.SimAnalysis,'arena_api.analyze_scenario':c.ScenarioAnalysis,
    'arena_api.benchmark':c.BenchmarkRequest,'arena_api.check_combo':c.ComboCheck,
    'eval_api.benchmark':c.BenchmarkRequest,'eval_api.match':c.MatchRequest,
    'eval_api.round_robin':c.RoundRobin,'eval_api.generate_scenarios':c.Generate,
    'eval_api.run_regression':c.Regression,'eval_api.tuner':c.Tuner,
    'eval_api.regression_save_baseline':c.Baseline,'eval_api.tuner_apply':c.ApplyWeights,
    'eval_api.cancel_job':c.Empty,
}
ASYNC={'table_analysis','create_coach','coach_message','arena_api.sim_analyze','replay_analyze',
       'arena_api.analyze_scenario','arena_api.benchmark','eval_api.benchmark',
       'eval_api.match','eval_api.round_robin','eval_api.generate_scenarios',
       'eval_api.run_regression','eval_api.tuner'}

QUERIES={'arena_api.list_scenarios':('category',),
         'replay_list':('offset',),
         'eval_api.list_scenarios':('category','source','difficulty','level'),
         'eval_api.history':('kind','limit'),'eval_api.benchmark_charts':('limit','era'),
         'eval_api.export_run':('format',)}


def error(code,message,status=400,fields=None):
    return jsonify(error=dict(code=code,message=message,request_id=g.request_id,fields=fields or [])),status


def project_task(item):
    metadata=json.loads(item.get('metadata') or '{}')
    operation=metadata.get('operation','legacy')
    if operation=='unspecified':
        operation='legacy'
    result=dict(type=operation,value=item['result']) if item['result'] is not None else None
    return dict(task_id=item['id'],status=item['status'],kind=item['kind'],room_id=item['room_id'],
                state_revision=item['revision'],created_at=item['created'],started_at=item['started'],
                ended_at=item['ended'],queued_ms=item['queued_ms'],compute_ms=item.get('compute_ms',0),
                network_ms=item.get('network_ms',0),commit_ms=item.get('commit_ms',0),
                result=result,error=item['error'],metadata=metadata,
                result_expired=bool(item.get('result_expired')))


def install(app):
    definitions={}
    def schema(model):
        value=model.model_json_schema(ref_template='#/components/schemas/{model}')
        definitions.update(value.pop('$defs',{}))
        definitions[model.__name__]=value
        return {'$ref':'#/components/schemas/'+model.__name__}
    error_schema=schema(c.Error)
    spec=dict(openapi='3.1.1',info=dict(title='Guandan public API',version='1.0.0'),
              servers=[{'url':'/api/v1'}],paths={},components={'schemas':definitions,
              'securitySchemes':{'session':{'type':'apiKey','in':'cookie','name':app.config['SESSION_COOKIE_NAME']},
                                 'csrf':{'type':'apiKey','in':'header','name':'X-CSRFToken'}}})

    def wrap(handler,endpoint,input_type,output_type):
        @wraps(handler)
        def dispatch(**kwargs):
            if request.args:
                try:
                    if set(request.args)-set(QUERIES.get(endpoint,())):
                        return error('invalid_query','未知查询参数')
                    c.Query.model_validate(dict(request.args))
                except ValidationError:
                    return error('invalid_query','查询参数无效')
            if request.method not in ('GET','HEAD','DELETE'):
                try:
                    (input_type or c.Empty).model_validate(request.get_json(silent=True) or {})
                except ValidationError as exc:
                    # Deliberately omit input values (passwords/keys can fail validation).
                    fields=[{'path':list(e['loc']),'type':e['type']} for e in exc.errors()]
                    return error('invalid_request','请求字段无效',400,fields)
            response=app.make_response(handler(**kwargs))
            if response.status_code>=400 or not response.is_json:
                return response
            value=response.get_json()
            if endpoint in ASYNC:
                if 'job_id' in value:
                    value={'task_id':value['job_id']}
                response.status_code=202
            if endpoint=='task':
                value=project_task(value)
            try:
                validated=output_type.model_validate(value)
            except ValidationError:
                app.logger.error('response_contract_failed endpoint=%s request_id=%s',endpoint,g.request_id)
                return error('internal_contract','服务响应不符合接口约定',500)
            response.set_data(validated.model_dump_json(by_alias=True,exclude_unset=True))
            return response
        return dispatch

    # Freeze handler references at construction. Both routes use the same
    # application command, with separate wire formats at the boundary.
    for rule in list(app.url_map.iter_rules()):
        if not rule.rule.startswith('/api/') or rule.rule.startswith('/api/v1/'):
            continue
        if rule.rule=='/api/config':
            continue  # legacy alias; the v1 name is preferences.
        endpoint=rule.endpoint
        if endpoint in ('eval_api.job_status','eval_api.cancel_job'):
            continue  # v1 always uses the shared task API.
        output=c.Accepted if endpoint in ASYNC else {
            'me':c.Session,'sign_in':c.Session,'redeem':c.Session,'table':c.Room,
            'command':c.Receipt,'task':c.Task,'coach_status':c.CoachStatus,'presence':c.Ok,
            'sign_out':c.Ok,'cancel':c.Cancelled,'preferences':c.Preferences,'join':c.Joined,
            'credential':c.Ok,'credentials':c.Credentials,'usage':c.Usage,'new_invite':c.InviteCreated,
            'users':c.Users,'user_update':c.Ok,'admin_profiles':c.ProfileList,
            'rotate_invite':c.RoomCreated,'replay_list':c.ReplayList,
            'replay_position':c.ReplayPosition}.get(endpoint,c.ObjectResponse)
        output={
            'profiles':c.PublicProfiles,'arena_api.list_models':c.LegacyCatalog,
            'arena_api.list_scenarios':c.ScenarioList,'arena_api.get_scenario':c.Scenario,
            'arena_api.get_perspectives':c.Perspectives,'arena_api.check_combo':c.ComboChecked,
            **{k:c.SimulatorSnapshot for k in ('arena_api.sim_init','arena_api.sim_init_custom','arena_api.sim_state','arena_api.sim_step')},
            'eval_api.list_scenarios':c.ResearchScenarios,'eval_api.history':c.ResearchHistory,
            'eval_api.history_detail':c.ResearchRun,'eval_api.export_run':c.ResearchRun,
            'eval_api.benchmark_charts':c.ResearchCharts,'eval_api.regression_latest':c.RegressionLatest,
            'eval_api.regression_save_baseline':c.BaselineSaved,'eval_api.tuner_best':c.TunerBest,
            'eval_api.tuner_apply':c.WeightsApplied}.get(endpoint,output)
        input_type=REQUESTS.get(endpoint)
        uri='/api/v1/'+rule.rule[len('/api/'):]
        methods=sorted(rule.methods-{'HEAD','OPTIONS'})
        if endpoint=='tables':
            handler=app.view_functions[endpoint]
            def table_dispatch(handler=handler,endpoint=endpoint,input_type=input_type):
                return wrap(handler,endpoint,input_type,c.RoomCreated if request.method=='POST' else c.RoomList)()
            dispatch=table_dispatch
        else:
            dispatch=wrap(app.view_functions[endpoint],endpoint,input_type,output)
        app.add_url_rule(uri,'v1.'+endpoint,dispatch,methods=methods)
        path=re.sub(r'<(?:\w+:)?(\w+)>',r'{\1}',rule.rule[len('/api'):])
        operations=spec['paths'].setdefault(path,{})
        for method in methods:
            method_output=(c.RoomCreated if method=='POST' else c.RoomList) if endpoint=='tables' else output
            public=endpoint in ('me','sign_in','redeem')
            op={'operationId':endpoint.replace('.','_')+'_'+method.lower(),
                'summary':endpoint.replace('_',' ').replace('.',' / '),
                'security':[] if public and method=='GET' else [{'csrf':[]}] if public else
                    [{'session':[],**({'csrf':[]} if method!='GET' else {})}],
                'parameters':[{'name':name,'in':'path','required':True,'schema':{'type':'integer' if 'int:'+name in rule.rule else 'string'}}
                              for name in re.findall(r'{(\w+)}',path)],
                'responses':{str(202 if endpoint in ASYNC else 201 if endpoint in ('redeem','new_invite') or (endpoint=='tables' and method=='POST') else 200):
                    {'description':'Success','content':{'application/json':{'schema':schema(method_output)}}}}}
            for code in (400,401,403,404,405,409,413,415,429,500,503):
                op['responses'][str(code)]={'description':'Structured failure','content':{'application/json':{'schema':error_schema}}}
            if method not in ('GET','DELETE'):
                op['requestBody']={'required':True,'content':{'application/json':{'schema':schema(input_type or c.Empty)}}}
            if method=='GET':
                for name in QUERIES.get(endpoint,()):
                    op['parameters'].append({'in':'query','name':name,
                        'schema':c.Query.model_json_schema()['properties'][name]})
            if endpoint=='eval_api.export_run':
                op['responses']['200']['content'].update({'text/csv':{'schema':{'type':'string'}},'text/html':{'schema':{'type':'string'}}})
            operations[method.lower()]=op
    # Reusable result schemas accompany dynamic historical research payloads.
    for model in (c.PlayerSnapshot,c.GameSnapshot,c.Analysis,c.Candidate):
        schema(model)
    app.extensions['api_contract']=spec
    spec['paths']['/catalog']={'get':dict(operationId='catalog_get',summary='Public algorithm and model configuration catalog',
        security=[{'session':[]}],responses={'200':{'description':'Success','content':{'application/json':{'schema':schema(c.Catalog)}}}})}
    spec['paths']['/openapi.json']={'get':dict(operationId='openapi_get',summary='OpenAPI 3.1 contract',
        security=[{'session':[]}],responses={'200':{'description':'OpenAPI document','content':{'application/json':{'schema':{'type':'object'}}}}})}
    for path in ('/catalog','/openapi.json'):
        for code in (401,403,405,429,500,503):
            spec['paths'][path]['get']['responses'][str(code)]={'description':'Structured failure',
                'content':{'application/json':{'schema':error_schema}}}

    @app.get('/api/v1/openapi.json')
    def api_contract():
        return jsonify(spec)

    @app.get('/api/v1/catalog')
    def catalog():
        from .catalog import catalog as algorithm_catalog
        from ..eval.store import CURRENT_RULES_VERSION
        from .billing import profiles
        value=dict(api_version='1.0.0',rules_version=CURRENT_RULES_VERSION,algorithms=algorithm_catalog(),
            llm_profiles={k:dict(label=p['label'],models=p['models']) for k,p in profiles(app.extensions['service_store']).items()},
            capabilities=dict(transport='polling',live_information='player_only',research_information='owned_scenarios',
                              max_online=20,max_tables=5,cpu_workers=1,llm_concurrency=2))
        return jsonify(c.Catalog.model_validate(value).model_dump(exclude_unset=True))
