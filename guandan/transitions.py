"""Authoritative validated actions and trick advancement, without HTTP or AI."""
from .rules import RulesEngine
from .state_utils import apply_play, next_active_player, start_new_trick


def trick_complete(state):
    table = state.table
    return table.last_played_player >= 0 and table.pass_count >= sum(
        p != table.last_played_player for p in state.active_players)


def commit_action(state, pid, cards, combo, log=None):
    """Apply an already validated action. Turn/trick policy stays with caller."""
    if cards:
        if log is not None:
            log.record_play(state.trick_number,pid,cards,combo)
        apply_play(state,pid,combo)
    else:
        if log is not None:
            log.record_pass(state.trick_number,pid,state.table.current_combo)
        state.table.record_pass(pid)
        state.current_player=(pid+1)%4


def play_action(state, pid, ids, log=None):
    if state.round_over or pid != state.current_player:
        raise ValueError('当前不能出牌')
    if not isinstance(ids,list) or any(type(i) is not int for i in ids) or len(set(ids))!=len(ids):
        raise ValueError('牌编号无效或重复')
    hand=state.hands[pid];by_id={c.id:c for c in hand}
    if not set(ids).issubset(by_id):
        raise ValueError('牌不在你的手中')
    cards=[by_id[i] for i in ids]
    validation=RulesEngine(state.level).validate_play(cards,hand,state.table,pid,state.finished_positions)
    if not validation.is_legal:
        raise ValueError('非法出牌或过牌：'+validation.reason.name)
    commit_action(state,pid,cards,validation.resolved_combo,log)
    return validation.resolved_combo


def advance(state):
    if len(state.finished_positions)>=3:
        state.round_over=True
        return
    if trick_complete(state):
        state.current_player=state.table.last_played_player
        start_new_trick(state)
    state.current_player=next_active_player(state,state.current_player)


def prepare_tribute(hands,positions,levels,level,defer_return_seats=()):
    from .tribute import plan_tribute,execute_tribute
    plan=plan_tribute(positions,levels,level,hands=hands)
    return execute_tribute(hands,plan,level,defer_return_seats=set(defer_return_seats))


def settle_round(state,levels):
    from .score import calculate_result,advance_level,is_game_won
    result=calculate_result(state.finished_positions[:3])
    winner=result.winning_team if is_game_won(levels[result.winning_team]) else None
    updated=list(levels)
    updated[result.winning_team]=advance_level(updated[result.winning_team],result.level_change)
    return result,updated,winner
