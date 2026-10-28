"""The public algorithm catalog also validates executable profile parameters."""
import copy
import math
from ..ai.registry import get_schema

LIMITS={'time_limit_ms':(1,10000),'exact_time_limit_ms':(1,10000),'num_samples':(1,128),
        'top_n':(1,64),'max_iterations':(1,10000),'max_depth':(1,60),'max_cards':(1,27),
        'refine_top_k':(1,64),'fusion_depth':(0,20),'exact_below_cards':(0,108),
        'rollout_depth':(0,200),'sim_pass_prob':(0,1)}


def catalog():
    schema=copy.deepcopy(get_schema())
    deciders=schema['decider']['models']
    schema['decider']['models']={k:v for k,v in deciders.items() if k in ('mc','ismcts','blind')}
    for name in ('informed','round','exact'):
        schema['decider']['models'][name]=copy.deepcopy(schema['inner_model']['models'][name])
    schema['decider']['models']['exact']['params']['time_limit_ms']=dict(type='int',default=1000,label='计算预算 ms')
    for category in schema.values():
        for model in category['models'].values():
            for key,param in model['params'].items():
                if param['type'] in ('int','float'):
                    lo,hi=LIMITS.get(key,(0,10000) if param['type']=='int' else (-100000,100000))
                    param.update(minimum=lo,maximum=hi)
    return schema


def _value(key,value,param,schema):
    kind=param['type']
    if kind in ('int','float'):
        if type(value) not in ((int,) if kind=='int' else (int,float)) or not math.isfinite(value):
            raise ValueError('算法参数类型无效: '+key)
        if not param['minimum']<=value<=param['maximum']:
            raise ValueError('算法参数超出范围: '+key)
    elif kind=='select':
        options=param['options']
        if set(options)=={'True','False'}:
            if type(value) is bool:return value
            if value in ('True','False'):return value=='True'
        if type(value) is not str or value not in options:
            raise ValueError('算法选项无效: '+key)
    elif kind=='ref':
        if not isinstance(value,str) or value not in schema[param['ref_category']]['models']:
            raise ValueError('算法引用无效: '+key)
    return value


def normalize(profile,defaults=None):
    schema=catalog();mid=profile['id'];model=schema['decider']['models'].get(mid)
    if model is None:raise ValueError('未知算法')
    flat={k:v for k,v in profile.items() if k not in ('id','label')}
    params=model['params']
    values={k:p['default'] for k,p in params.items()}
    values.update({k:v for k,v in (defaults or {}).items() if k in params})
    values.update({k:v for k,v in flat.items() if k in params})
    allowed=dict(params)
    if mid in ('mc','ismcts'):
        for prefix,category in [('inner','inner_model'),('enumerator','enumerator')]:
            selected=values[prefix]
            if not isinstance(selected,str) or selected not in schema[category]['models']:
                raise ValueError('算法引用无效: '+prefix)
            for key,p in schema[category]['models'][selected]['params'].items():
                dotted=prefix+'.'+key
                allowed[dotted]=p
                values[dotted]=flat.get(dotted,p['default'])
                if prefix=='enumerator':
                    allowed[key]=p
                    if key in flat:values[key]=flat[key]
    if set(flat)-set(allowed):raise ValueError('未知算法参数')
    clean={k:_value(k,v,allowed[k],schema) for k,v in values.items()}
    return dict(id=mid,**({'label':str(profile['label'])[:80]} if profile.get('label') else {}),**clean)
