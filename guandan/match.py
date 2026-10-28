"""Seat-independent round orchestration using the existing engine and rules."""
import random
from dataclasses import asdict

from .card import Card, Rank, Suit
from .combo import Combo, ComboType
from .deck import Deck
from .game_state import GameState
from .table import TableState
from .rules import RulesEngine
from .score import calculate_result, advance_level, is_game_won
from .state_utils import apply_play, start_new_trick, next_active_player
from .tribute import plan_tribute, execute_tribute, return_candidates
from .ai.action_log import ActionLog, Action
from .ai.player_view import PlayerView
from .projections import public_snapshot


def combo_dump(combo):
    if combo is None:
        return None
    return dict(combo_type=int(combo.combo_type), cards=[c.id for c in combo.cards],
                main_rank=int(combo.main_rank), length=combo.length, level=combo.level,
                secondary_rank=int(combo.secondary_rank) if combo.secondary_rank is not None else None,
                side_type=combo.side_type, suit=int(combo.suit) if combo.suit is not None else None,
                wild_indices=list(combo.wild_indices))


def combo_load(value):
    if value is None:
        return None
    value = dict(value)
    value.update(combo_type=ComboType(value['combo_type']), cards=tuple(Card.from_id(i) for i in value['cards']),
                 main_rank=Rank(value['main_rank']), wild_indices=tuple(value['wild_indices']),
                 secondary_rank=Rank(value['secondary_rank']) if value['secondary_rank'] is not None else None,
                 suit=Suit(value['suit']) if value['suit'] is not None else None)
    return Combo(**value)


class Match:
    def __init__(self):
        self.state = None
        self.log = ActionLog()
        self.levels = [2,2]
        self.results = []
        self.tribute = []
        self.pending = []
        self.winner = None

    def deal(self, human_seats, seed=None, rng=None):
        if self.state is not None and not self.state.round_over:
            raise ValueError('当前局尚未结束')
        if self.winner is not None:
            raise ValueError('本场已结束，请创建新牌桌')
        rng = rng if rng is not None else random.Random(seed)
        hands = Deck.deal(Deck.shuffle(Deck.create(),rng=rng))
        number = self.state.round_number+1 if self.state else 1
        level = self.levels[self.results[-1]['winning_team']] if self.results else 2
        leader = rng.randrange(4) if not self.results else self.results[-1]['positions'][0]
        self.pending = []
        self.log = ActionLog()
        if self.results:
            from .transitions import prepare_tribute
            hands,plan=prepare_tribute(hands,self.results[-1]['positions'],self.levels,level,human_seats)
            leader = plan.leader
            self.tribute.append(dict(round=number,anti_tribute=plan.anti_tribute,leader=leader,
                                      exchanges=[e.to_dict() for e in plan.exchanges]))
            self.pending = [dict(payer=e.payer,receiver=e.receiver,paid_card=e.paid_card.id)
                            for e in plan.exchanges if e.paid_card and e.returned_card is None]
        self.state = GameState(level=level,round_number=number,hands=hands,current_player=leader,
                                table=TableState(trick_leader=leader),trick_number=1)

    def return_card(self, pid, card_id):
        exchange = next((e for e in self.pending if e['receiver']==pid),None)
        if not exchange:
            raise ValueError('你没有待还贡的牌')
        hand = self.state.hands[pid]
        legal = self.return_options(pid,exchange)
        card = next((c for c in legal if c.id==card_id),None)
        if card is None:
            raise ValueError('还贡须选择合法的原手牌（不超过 10 且非级牌，有牌可选时）')
        hands = list(self.state.hands)
        hands[pid] = tuple(c for c in hand if c.id!=card_id)
        hands[exchange['payer']] += (card,)
        self.state.hands = tuple(hands)
        self.pending.remove(exchange)
        for e in self.tribute[-1]['exchanges']:
            if e['payer']==exchange['payer'] and e['receiver']==pid:
                e['returned'] = card.display

    def act(self, pid, ids):
        state = self.state
        if state is None or state.round_over or self.pending or pid!=state.current_player:
            raise ValueError('当前不能出牌')
        from .transitions import play_action, advance
        play_action(state,pid,ids,self.log)
        if len(state.finished_positions)>=3:
            from .transitions import settle_round
            result,self.levels,self.winner=settle_round(state,self.levels)
            self.results.append(asdict(result))
            state.round_over=True
            return
        advance(state)

    def view(self,pid):
        return PlayerView(self.state,pid,self.log,self.tribute)

    def return_options(self,pid,exchange):
        original=[c for c in self.state.hands[pid] if c.id!=exchange['paid_card']]
        return return_candidates(original,self.state.level) or original

    def public(self,pid):
        if self.state is None:
            return None
        value=public_snapshot(self.view(pid))
        value.update(round_over=self.state.round_over,levels=self.levels,results=self.results,winner=self.winner,
                     pending_returns=[dict(e,legal_ids=[c.id for c in self.return_options(pid,e)]) for e in self.pending if e['receiver']==pid])
        return value

    def dump(self):
        s=self.state
        game=None
        if s:
            game=dict(level=s.level,round_number=s.round_number,hands=[[c.id for c in h] for h in s.hands],
                      played_cards=[c.id for c in s.played_cards],finished_positions=s.finished_positions,
                      current_player=s.current_player,trick_number=s.trick_number,round_over=s.round_over,
                      table=dict(current_combo=combo_dump(s.table.current_combo),last_played_player=s.table.last_played_player,
                                 pass_count=s.table.pass_count,trick_leader=s.table.trick_leader,
                                 trick_history=[[p,combo_dump(c)] for p,c in s.table.trick_history]))
        actions=[dict(seq=a.seq,trick_id=a.trick_id,player=a.player,type=a.type,cards=[c.id for c in a.cards],
                      combo=combo_dump(a.combo),passed_on=combo_dump(a.passed_on)) for a in self.log]
        return dict(snapshot_version=1,game=game,actions=actions,levels=self.levels,results=self.results,tribute=self.tribute,
                    pending=self.pending,winner=self.winner)

    @classmethod
    def load(cls,value):
        if not isinstance(value,dict) or value.get('snapshot_version',0) not in (0,1):
            raise ValueError('Unsupported match snapshot version')
        match=cls()
        for key in ('levels','results','tribute','pending','winner'):
            setattr(match,key,value[key])
        if value['game']:
            s=dict(value['game']);t=dict(s.pop('table'))
            t['current_combo']=combo_load(t['current_combo'])
            t['trick_history']=[(p,combo_load(c)) for p,c in t['trick_history']]
            s['table']=TableState(**t)
            s['hands']=tuple(tuple(Card.from_id(i) for i in h) for h in s['hands'])
            s['played_cards']=[Card.from_id(i) for i in s['played_cards']]
            match.state=GameState(**s)
        for a in value['actions']:
            a=dict(a)
            a.update(cards=tuple(Card.from_id(i) for i in a['cards']),combo=combo_load(a['combo']),passed_on=combo_load(a['passed_on']))
            match.log._actions.append(Action(**a))
        match.log._seq=len(match.log._actions)
        return match
