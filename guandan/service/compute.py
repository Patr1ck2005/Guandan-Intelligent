"""Picklable CPU work. No Flask state, account data, or credentials cross this boundary."""
from dataclasses import asdict
import time
from ..ai.registry import create_agent_for_player
from ..ai.agent import HeuristicAgent
from ..rules import RulesEngine


MC_FAST = dict(decider={'default_model':'mc','model_params':{'mc':{
    'num_samples':8,'time_limit_ms':2000,'inner':'fast','enumerator':'top_n','top_n':5}}})


def legal_choice(view, cards):
    ids=[c.id for c in cards]
    return len(ids)==len(set(ids)) and set(ids).issubset({c.id for c in view.my_hand}) and RulesEngine(view.level).validate_play(
        cards,view.my_hand,view.table,view.player_id,view.finished_positions).is_legal


def fallback(view):
    cards=HeuristicAgent().choose_play(view)
    if not legal_choice(view,cards):
        from ..combo_finder import ComboFinder
        finder=ComboFinder(view.my_hand,view.level)
        if RulesEngine(view.level).can_pass(view.table,view.player_id):
            cards=[]
        else:
            combo=finder.pick_lead()
            cards=list(combo.cards) if combo else [view.my_hand[0]]
    if not legal_choice(view,cards):
        raise ValueError('No legal fallback')
    return [c.id for c in cards]


def decide(view, kind='mc', configuration=None):
    started=time.monotonic()
    import copy
    cfg=copy.deepcopy(configuration or MC_FAST)
    cfg.setdefault('decider',{})['default_model']=kind
    agent=create_agent_for_player(cfg,view.player_id)
    try:
        cards=agent.choose_play(view)
        if not legal_choice(view,cards):
            raise ValueError('illegal agent output')
        return dict(card_ids=[c.id for c in cards],metrics={'source':kind,'fallback':False,'elapsed_ms':round(1000*(time.monotonic()-started),1)})
    except Exception:
        return dict(card_ids=fallback(view),metrics={'source':'fallback','fallback':True,'error_category':'calculation'})


def analyze(view, kind='blind', configuration=None):
    import copy
    cfg=copy.deepcopy(configuration or MC_FAST)
    cfg.setdefault('decider',{})['default_model']=kind
    agent=create_agent_for_player(cfg,view.player_id)
    if hasattr(agent,'analyze'):
        return asdict(agent.analyze(view))
    from ..ai.models.blind_scorer import BlindScorer
    return asdict(BlindScorer().analyze(view))


def prepare_coach(view):
    from ..ai.llm.coach import CoachSession
    from ..ai.llm.config import LLMConfig
    return CoachSession(view,LLMConfig(provider='bai',api_key='not-resolved-until-send')).prepared()
