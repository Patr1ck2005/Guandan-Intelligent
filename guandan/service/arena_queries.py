"""Read-only scenario and catalog HTTP projections; no runtime game globals."""
from flask import request, jsonify
from ..card import Card
from ..combo_parser import ComboParser
from ..ai.registry import get_schema
from ..arena.scenarios import ALL_SCENARIOS, get_scenario_by_id, list_categories
from ..eval.common import _card_json, _cards_json, _build_view, _rank_signature
from ..constants import COMBO_TYPE_CN as _COMBO_TYPE_CN


def list_models():
    schema = get_schema()
    decider = schema.get("decider", {}).get("models", {})
    inner = schema.get("inner_model", {}).get("models", {})
    enumerator = schema.get("enumerator", {}).get("models", {})
    return jsonify({
        "outer": [{"id": mid, "name": m["name"], "description": m.get("description", ""),
                   "is_mc": m.get("is_mc", False)} for mid, m in decider.items()],
        "inner": [{"id": mid, "name": m["name"], "description": m.get("description", "")}
                  for mid, m in inner.items()],
        "enumerator": [{"id": mid, "name": m["name"], "description": m.get("description", "")}
                       for mid, m in enumerator.items()],
    })

def list_scenarios():
    cat = request.args.get("category")
    scenarios = ALL_SCENARIOS
    if cat:
        scenarios = [s for s in scenarios if s.category == cat]
    return jsonify({
        "scenarios": [{"id": s.id, "name": s.name, "category": s.category,
                       "description": s.description, "hand_size": len(s.hand),
                       "has_table": s.table is not None,
                       "played_count": len(s.played_cards)} for s in scenarios],
        "categories": list_categories(),
    })

def get_scenario(scenario_id):
    s = get_scenario_by_id(scenario_id)
    if not s:
        return jsonify({"error": "Not found"}), 404
    return jsonify({
        "id": s.id, "name": s.name, "category": s.category,
        "description": s.description, "level": s.level,
        "hand": _cards_json(s.hand, s.level),
        "table": _cards_json(s.table or [], s.level),
        "table_player": s.table_player,
        "played_cards": _cards_json(s.played_cards, s.level),
        "opponents": {str(p): _cards_json(ids, s.level) for p, ids in s.opponents.items()},
        "expected_play": s.expected_play,
        "expected_pass": s.expected_pass,
        "reasoning": s.reasoning,
    })

def get_perspectives(scenario_id):
    """Return the PlayerView for each of the 4 player perspectives."""
    s = get_scenario_by_id(scenario_id)
    if not s:
        return jsonify({"error": "Not found"}), 404

    perspectives = {}
    player_names = ["你", "AI-右家", "AI-对家", "AI-左家"]
    for p in range(4):
        view = _build_view(s, perspective=p)
        pj = view.to_json()
        pj["player_name"] = player_names[p]
        # view.my_hand is p's own hand for EVERY perspective (the scenario is
        # omniscient data); opponent_hand_size(p) was always 0 for p > 0
        # because a seat is never its own opponent. Card faces stay hidden
        # for p > 0 (only sizes are public).
        pj["my_hand"] = [_card_json(c, s.level) for c in view.my_hand] if p == 0 else []
        pj["my_hand_size"] = len(view.my_hand)
        perspectives[str(p)] = pj

    return jsonify({
        "scenario_id": s.id,
        "level": s.level,
        "perspectives": perspectives,
    })

def check_combo():
    """Validate whether a set of cards forms a legal combo."""
    data = request.get_json() or {}
    card_ids = data.get("card_ids", [])
    level = data.get("level", 2)

    if not isinstance(card_ids, list):
        return jsonify({"valid": False, "combo_type": None,
                        "error": "card_ids 必须是数组"}), 400
    try:
        level = int(level)
    except (TypeError, ValueError):
        return jsonify({"valid": False, "combo_type": None,
                        "error": "level 必须是 2-14 的整数"}), 400
    if not (2 <= level <= 14):
        return jsonify({"valid": False, "combo_type": None,
                        "error": "level 必须是 2-14"}), 400

    if not card_ids:
        return jsonify({"valid": True, "combo_type": None, "error": ""})

    seen = set()
    for cid in card_ids:
        if not isinstance(cid, int) or not (0 <= cid <= 107):
            return jsonify({"valid": False, "combo_type": None,
                            "error": f"非法牌 ID: {cid}"}), 400
        if cid in seen:
            return jsonify({"valid": False, "combo_type": None,
                            "error": f"重复牌 ID: {cid}"}), 400
        seen.add(cid)

    try:
        cards = [Card.from_id(i) for i in card_ids]
        parser = ComboParser(level)
        combo = parser.parse(cards)
    except Exception:
        return jsonify({"valid": False, "combo_type": None,
                        "error": "无法解析的牌型"}), 200
    if combo:
        return jsonify({
            "valid": True,
            "combo_type": _COMBO_TYPE_CN.get(combo.combo_type.value, combo.combo_type.name),
            "error": "",
        })
    else:
        return jsonify({
            "valid": False,
            "combo_type": None,
            "error": "无法识别的牌型组合",
        })

def install(app):
    app.add_url_rule('/api/arena/models',"arena_api.list_models",list_models,methods=['GET'])
    app.add_url_rule('/api/arena/scenarios',"arena_api.list_scenarios",list_scenarios,methods=['GET'])
    app.add_url_rule('/api/arena/scenarios/<scenario_id>',"arena_api.get_scenario",get_scenario,methods=['GET'])
    app.add_url_rule('/api/arena/scenarios/<scenario_id>/perspectives',"arena_api.get_perspectives",get_perspectives,methods=['GET'])
    app.add_url_rule('/api/arena/check_combo',"arena_api.check_combo",check_combo,methods=['POST'])
