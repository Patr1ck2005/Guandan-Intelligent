"""Versioned wire models. Engine dataclasses remain independent of Pydantic."""
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, JsonValue, RootModel, model_validator

Seat=Annotated[int,Field(ge=0,le=3)]
CardId=Annotated[int,Field(ge=0,le=107)]
Identifier=Annotated[str,Field(min_length=8,max_length=80)]


class Wire(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True,allow_inf_nan=False)


class Empty(Wire):
    pass


class Login(Wire):
    name: str=Field(min_length=2,max_length=32)
    password: str=Field(min_length=1,max_length=200)


class Redeem(Login):
    password: str=Field(min_length=12,max_length=200)
    token: str=Field(min_length=8,max_length=128)


class Selection(Wire):
    profile: str
    model: str
    funding: Literal['site','personal']
    speed: Literal['standard','quick']='standard'


class Credential(Wire):
    api_key: str=Field(min_length=8,max_length=4096,json_schema_extra={'writeOnly':True})


class Invite(Wire):
    role: Literal['admin','user']='user'


class AccountUpdate(Wire):
    active: bool|None=None
    password: str|None=Field(default=None,min_length=12,max_length=200,json_schema_extra={'writeOnly':True})


class Provider(Wire):
    label: str
    provider: Literal['bai','deepseek','custom']='custom'
    api_base_url: str
    api_key_env: str
    models: list[str]=Field(min_length=1,max_length=20)


class Providers(RootModel[dict[str,Provider]]):
    pass


class RoomCreate(Wire):
    mode: Literal['practice','friends']='practice'
    ai: Literal['mc','blind','llm']='mc'
    name: str=Field(default='一起练习',min_length=1,max_length=40)
    selection: Selection|None=None
    llm_seats: list[Seat]=Field(default_factory=lambda:[1],max_length=4)


class Join(Wire):
    token: str=Field(min_length=8,max_length=256)


class Presence(Wire):
    online: bool=True


class Command(Wire):
    command_id: Identifier
    state_revision: int=Field(ge=1)
    action: Literal['seat','ready','start','next','play','pass','return','auto','resume','close','leave']
    seat: Seat|None=None
    enabled: bool|None=None
    confirm_funding: bool|None=None
    card_id: CardId|None=None
    card_ids: list[CardId]|None=None

    @model_validator(mode='after')
    def action_fields(self):
        required={'seat':'seat','return':'card_id','play':'card_ids','auto':'enabled','ready':'enabled'}
        field=required.get(self.action)
        if field and getattr(self,field) is None:
            raise ValueError('动作缺少必要字段')
        if self.action == 'play' and not self.card_ids:
            raise ValueError('出牌至少需要一张牌')
        if self.card_ids is not None and len(set(self.card_ids))!=len(self.card_ids):
            raise ValueError('牌不能重复')
        return self


class AnalysisRequest(Wire):
    kind: Literal['mc','blind','llm']='mc'
    selection: Selection|None=None
    state_revision: int|None=Field(default=None,ge=1)


class CoachCreate(Wire):
    source: Literal['room','arena']='room'
    room_id: str|None=None
    sim_id: str|None=None
    perspective: Seat=0
    selection: Selection
    state_revision: int|None=Field(default=None,ge=1)


class CoachMessage(Wire):
    question: str=Field(min_length=1,max_length=4000)
    message_id: Identifier
    session_revision: int=Field(ge=0)


class ScenarioInit(Wire):
    scenario_id: str


class CustomInit(Wire):
    hands: dict[str,list[CardId]]
    table: list[CardId]=Field(default_factory=list)
    level: int=Field(default=2,ge=2,le=14)
    table_player: Seat=0
    current_player: Seat=0


class SimId(Wire):
    sim_id: str


class SimStep(SimId):
    command_id: Identifier
    state_revision: int=Field(ge=1)
    player_id: Seat|None=None
    card_ids: list[CardId]=Field(default_factory=list)
    passed: bool=Field(default=False,alias='pass')


class ModelProfile(BaseModel):
    # Algorithm parameters are catalog-defined; the factory validates names,
    # types and ranges. They are not arbitrary HTTP or credential settings.
    model_config=ConfigDict(extra='allow',strict=True)
    id: Literal['blind','mc','ismcts','llm','informed','round','exact']
    label: str|None=None


class ScenarioAnalysis(ScenarioInit):
    perspective: Seat=0
    models: list[ModelProfile]=Field(min_length=1,max_length=4)


class SimAnalysis(SimId):
    perspective: Seat|None=None
    models: list[ModelProfile]=Field(min_length=1,max_length=4)
    state_revision: int|None=Field(default=None,ge=1)


class BenchmarkRequest(Wire):
    models: list[ModelProfile]=Field(min_length=1,max_length=4)
    category: str|None=None
    source: str|None=None
    difficulty: str|None=None
    max_scenarios: int=Field(default=0,ge=0,le=2000)


class MatchRequest(Wire):
    a: ModelProfile
    b: ModelProfile
    n_games: int=Field(default=1,ge=1,le=20)
    seed: int=0
    max_workers: Literal[1]=1


class RoundRobin(Wire):
    models: list[ModelProfile]=Field(min_length=2,max_length=4)
    n_games: int=Field(default=1,ge=1,le=20)
    seed: int=0
    max_workers: Literal[1]=1


class Generate(Wire):
    n: int=Field(default=10,ge=1,le=50)
    level: int=Field(default=2,ge=2,le=14)
    max_cards: int=Field(default=4,ge=1,le=8)
    seed: int=0
    time_limit_ms: int=Field(default=1000,ge=100,le=5000)


class Regression(Wire):
    match_n_games: int=Field(default=3,ge=1,le=10)
    seed: int=4242


class Tuner(Wire):
    max_candidates: int=Field(default=12,ge=1,le=60)
    games_per_candidate: int=Field(default=8,ge=1,le=60)
    max_seconds: float=Field(default=600,ge=30,le=1200)
    max_workers: Literal[1]=1
    seed: int=7000


class Baseline(Wire):
    run_id: int=Field(ge=1)


class ApplyWeights(Wire):
    run_id: int|None=Field(default=None,ge=1)
    weights: dict[str,float]|None=None


class ComboCheck(Wire):
    card_ids: list[CardId]
    level: int=Field(default=2,ge=2,le=14)


class User(Wire):
    id: str
    name: str
    role: Literal['admin','user']


class Session(Wire):
    user: User|None
    csrf_token: str


class Receipt(Wire):
    room_id: str
    state_revision: int


class Accepted(Wire):
    task_id: str
    room_id: str|None=None
    state_revision: int|None=None
    session_id: str|None=None
    snapshot_id: str|None=None
    session_revision: int|None=None


class Card(Wire):
    id: CardId
    display: str


class Combo(Wire):
    type: str
    cards: list[CardId]


class Table(Wire):
    combo: Combo|None
    last_player: int
    leader: Seat
    passes: int


class Action(Wire):
    seq: int
    trick: int
    player: Seat
    type: Literal['play','pass']
    cards: list[CardId]
    passed_on: Combo|None


class PlayerSnapshot(Wire):
    player_id: Seat
    teammate_id: Seat
    level: int
    round: int
    trick: int
    current_player: Seat
    hand: list[Card]
    other_hand_sizes: dict[str,int]
    finished: list[Seat]
    played_cards: list[CardId]
    table: Table
    actions: list[Action]
    tribute: list[dict[str,JsonValue]]


class GameSnapshot(PlayerSnapshot):
    round_over: bool
    levels: list[int]
    results: list[dict[str,JsonValue]]
    winner: int|None
    pending_returns: list[dict[str,JsonValue]]


class Member(Wire):
    user_id: str
    name: str
    seat: Seat|None
    ready: bool
    auto: bool
    online: bool


class Room(Wire):
    room_id: str
    state_revision: int
    task_id: str|None
    name: str
    owner: str
    viewer_id: str
    seat: Seat|None
    status: Literal['lobby','active','tribute','round_over','paused','closed','complete']
    mode: Literal['practice','friends']
    ai: Literal['mc','blind','llm']
    selection: Selection|None
    llm_seats: list[Seat]
    members: list[Member]
    game: GameSnapshot|None
    thinking: bool
    turn_deadline: float
    pause_reason: str|None
    metrics: list[dict[str,JsonValue]]
    allowed_actions: list[str]=Field(default_factory=list)


class Candidate(Wire):
    combo_type: str
    cards: list[str]
    card_ids: list[CardId]
    score: float|None=None
    win_rate: float|None=None
    reasoning: str=''
    detail: dict[str,JsonValue]|None=None


class Analysis(Wire):
    candidates: list[Candidate]
    choice: Candidate|None=None
    pass_chosen: bool
    metrics: dict[str,JsonValue]
    model_name: str
    room_id: str|None=None
    state_revision: int|None=None
    task_id: str|None=None
    replay_round: int|None=None
    replay_step: int|None=None


class Source(Wire):
    source: Literal['room','arena']
    room_id: str|None=None
    sim_id: str|None=None
    perspective: Seat|None=None
    state_revision: int


class Evidence(Candidate):
    id: int
    kind: Literal['heuristic_estimate']


class CoachSnapshot(Source):
    session_id: str
    snapshot_id: str
    snapshot: PlayerSnapshot
    evidence: list[Evidence]
    explanation_kind: Literal['generated_explanation']
    task_id: str
    session_revision: int


class CoachAnswer(Source):
    session_id: str
    snapshot_id: str
    session_revision: int
    answer: str
    candidate_ids: list[int]
    explanation_kind: Literal['generated_explanation']
    model: str|None
    provider: str
    usage: dict[str,JsonValue]
    elapsed_ms: float|None
    cost_usd: float|None
    stale: bool
    task_id: str


class CoachStatus(Source):
    stale: bool
    snapshot_id: str
    session_revision: int


class ArenaResult(Analysis):
    model_id: str
    scenario_id: str|None=None
    scenario_name: str|None=None
    category: str|None=None
    model: str|None=None
    correct: bool|None=None
    choice_type: str|None=None
    chosen_cards: list[str]|None=None
    elapsed_ms: float|None=None


class ArenaResults(Wire):
    source: Literal['arena']|None=None
    sim_id: str|None=None
    perspective: Seat|None=None
    state_revision: int|None=None
    current_player: Seat|None=None
    scenario: dict[str,JsonValue]|None=None
    results: list[ArenaResult]
    summary: list[dict[str,JsonValue]]
    task_id: str


class ActionResult(Wire):
    room_id: str|None=None
    state_revision: int|None=None
    metrics: dict[str,JsonValue]|None=None
    discarded: bool=False
    reason: str|None=None


class EvaluationResult(Wire):
    run_id: int
    result: dict[str,JsonValue]


class AnalysisPayload(Wire):
    type: Literal['analysis']
    value: Analysis


class CoachSnapshotPayload(Wire):
    type: Literal['coach_snapshot']
    value: CoachSnapshot


class CoachAnswerPayload(Wire):
    type: Literal['coach_answer']
    value: CoachAnswer


class ArenaPayload(Wire):
    type: Literal['arena_analysis']
    value: ArenaResults


class ActionPayload(Wire):
    type: Literal['room_action']
    value: ActionResult


class EvaluationPayload(Wire):
    type: Literal['evaluation']
    value: EvaluationResult


class LegacyPayload(Wire):
    type: Literal['legacy']
    value: dict[str,JsonValue]


TaskPayload=Annotated[AnalysisPayload|CoachSnapshotPayload|CoachAnswerPayload|ArenaPayload|
                      ActionPayload|EvaluationPayload|LegacyPayload,Field(discriminator='type')]


class Task(Wire):
    task_id: str
    status: Literal['queued','running','complete','failed','cancelled','interrupted']
    kind: Literal['cpu','llm']
    room_id: str|None
    state_revision: int|None
    created_at: float
    started_at: float|None
    ended_at: float|None
    queued_ms: float
    compute_ms: float
    network_ms: float
    commit_ms: float
    result: TaskPayload|None
    error: str|None
    metadata: dict[str,JsonValue]
    result_expired: bool


class ObjectResponse(RootModel[dict[str,JsonValue]]):
    """Catalog and historical research records have versioned dynamic fields."""


class Ok(Wire):
    ok: bool


class Cancelled(Ok):
    status: Literal['queued','running','complete','failed','cancelled','interrupted']


class Preferences(Wire):
    selection: Selection|None


class RoomCreated(Wire):
    room_id: str
    invite: str


class Joined(Wire):
    room_id: str


class RoomSummary(Wire):
    room_id: str
    name: str
    status: str
    players: int


class RoomList(Wire):
    rooms: list[RoomSummary]


class ReplayRound(Wire):
    round_number: int
    steps: int|None
    positions: list[Seat]
    winning_team: Literal[0,1]
    level_change: int


class ReplayRoom(Wire):
    room_id: str
    name: str
    updated_at: float
    seat: Seat
    rounds: list[ReplayRound]


class ReplayList(Wire):
    rooms: list[ReplayRoom]
    next_offset: int|None


class ReplayPosition(Wire):
    room_id: str
    round_number: int
    step: int
    steps: int
    rules_version: str
    can_analyze: bool
    trick_starts: dict[str,int]
    game: GameSnapshot


class ReplayAnalysis(Wire):
    kind: Literal['mc','blind']='mc'


class CredentialSummary(Wire):
    profile: str
    updated: float


class Credentials(Wire):
    credentials: list[CredentialSummary]


class InviteCreated(Wire):
    token: str


class AdminUser(User):
    active: int
    created: float


class Users(Wire):
    users: list[AdminUser]


class ProfileList(Wire):
    profiles: dict[str,Provider]


class CallSummary(Wire):
    source: Literal['site','personal']
    status: Literal['started','complete','failed','interrupted']
    usage: dict[str,JsonValue]|None
    started: float
    ended: float|None
    model: str
    profile: str
    room_id: str|None
    task_id: str|None


class Usage(Wire):
    day: str
    timezone: Literal['Asia/Singapore']
    site_remaining: int
    per_user_limit: int
    site_limit: int
    calls: list[CallSummary]
    cost_usd: float|None


class DisplayCard(Card):
    rank: int
    rank_name: str
    suit: int
    suit_name: str
    is_wild: bool
    is_joker: bool


class SimPlayer(Wire):
    id: Seat
    name: str
    hand_size: int
    hand: list[DisplayCard]
    finished: bool
    is_current: bool


class SimCombo(Wire):
    type: str
    type_cn: str
    cards: list[DisplayCard]
    length: int
    last_player: Seat|None=None


class SimAction(Wire):
    player: Seat
    passed: bool=Field(alias='pass')
    combo: SimCombo|None=None


class FinishedSeat(Wire):
    id: Seat
    name: str


class SimulatorSnapshot(Wire):
    sim_id: str
    state_revision: int
    players: list[SimPlayer]
    table_combo: SimCombo|None
    trick_history: list[SimAction]
    current_player: Seat
    trick_number: int
    can_pass: bool
    round_over: bool
    level: int
    finished_positions: list[FinishedSeat]
    trick_leader: Seat
    pass_count: int


class ScenarioSummary(Wire):
    id: str
    name: str
    category: str
    description: str
    hand_size: int
    has_table: bool
    played_count: int


class ScenarioList(Wire):
    scenarios: list[ScenarioSummary]
    categories: list[str]


class Scenario(Wire):
    id: str
    name: str
    category: str
    description: str
    level: int
    hand: list[DisplayCard]
    table: list[DisplayCard]
    table_player: Seat
    played_cards: list[DisplayCard]
    opponents: dict[str,list[DisplayCard]]
    expected_play: list[CardId]|None
    expected_pass: bool
    reasoning: str


class Perspectives(Wire):
    scenario_id: str
    level: int
    perspectives: dict[str,dict[str,JsonValue]]


class ComboChecked(Wire):
    valid: bool
    combo_type: str|None
    error: str


class ModelDescription(Wire):
    id: str
    name: str
    description: str
    is_mc: bool|None=None


class LegacyCatalog(Wire):
    outer: list[ModelDescription]
    inner: list[ModelDescription]
    enumerator: list[ModelDescription]


class PublicProfile(Wire):
    label: str
    models: list[str]
    site_available: bool|None=None


class PublicProfiles(Wire):
    profiles: dict[str,PublicProfile]
    params: dict[str,dict[str,JsonValue]]


class Catalog(Wire):
    api_version: str
    rules_version: str
    algorithms: dict[str,dict[str,JsonValue]]
    llm_profiles: dict[str,PublicProfile]
    capabilities: dict[str,JsonValue]


class ResearchModel(Wire):
    model_id: str
    model_name: str|None
    accuracy: float|None
    elo: float|None
    wins: int|None
    losses: int|None
    avg_ms: float|None
    extra: dict[str,JsonValue]


class ResearchRun(Wire):
    id: int
    ts_utc: str
    kind: str
    params: dict[str,JsonValue]
    seed: int|None
    summary: dict[str,JsonValue]
    git_commit: str|None
    notes: str|None
    rules_era: str
    models: list[ResearchModel]


class ResearchHistory(Wire):
    runs: list[ResearchRun]


class ResearchScenarios(Wire):
    scenarios: list[dict[str,JsonValue]]
    counts: dict[str,JsonValue]


class ResearchCharts(Wire):
    generated_at: str
    runs_scanned: int
    empty: bool
    ladder: list[dict[str,JsonValue]]
    matchups: list[dict[str,JsonValue]]
    timeline: list[dict[str,JsonValue]]
    decision: list[dict[str,JsonValue]]
    rules_era: str
    available_eras: dict[str,JsonValue]
    rules_era_note: str
    unknown: dict[str,JsonValue]


class RegressionLatest(Wire):
    run: ResearchRun|None
    baseline_run_id: int|None
    verdict: str|None=None


class BaselineSaved(Wire):
    saved: bool
    run_id: int


class TunerBest(Wire):
    run: ResearchRun|None
    best: dict[str,JsonValue]|None=None


class WeightsApplied(Wire):
    applied: bool
    diff: dict[str,dict[str,float|None]]
    note: str


class Query(BaseModel):
    model_config=ConfigDict(extra='forbid')
    category: str|None=None
    source: str|None=None
    difficulty: str|None=None
    level: int|None=Field(default=None,ge=2,le=14)
    limit: int|None=Field(default=None,ge=1,le=2000)
    offset: int|None=Field(default=None,ge=0,le=100000)
    era: str|None=Field(default=None,min_length=1,max_length=80)
    kind: str|None=None
    format: Literal['json','csv','html']|None=None


class ErrorDetail(Wire):
    code: str
    message: str
    request_id: str
    fields: list[dict[str,JsonValue]]=Field(default_factory=list)


class Error(Wire):
    error: ErrorDetail
