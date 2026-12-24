from pydantic import BaseModel, create_model, Field, field_validator
from collections import defaultdict
from enum import Enum, StrEnum
from datetime import datetime
from typing import Literal
from pathlib import Path
import random
import ollama

MIN_URGENCY = 1
MAX_URGENCY = 10
MAX_DISCUSSION_TURNS = 2
URGENCY_REQUIREMENT = 3

game_rules = Path("GAME_RULES.md").read_text(encoding="utf-8")

chat_log = []
current_phase = None
current_day = 0
last_speaker_name = None

#---------------------------------------------------------------------------------------------------------------
#   ROLES
#---------------------------------------------------------------------------------------------------------------

class RoleData(BaseModel):
    name: str
    is_town: bool
    has_action: bool
    action_description: str | None = None

class Role(Enum):
    NEIGHBOR = RoleData(
        name="NEIGHBOR",
        is_town=True,
        has_action=False,
    )
    SPY = RoleData(
        name="SPY",
        is_town=False,
        has_action=True,
        action_description="The action plants a bug at the player's location.",
    )

#---------------------------------------------------------------------------------------------------------------
#   PHASES
#---------------------------------------------------------------------------------------------------------------

class PhaseData(BaseModel):
    name: str
    goal: str

class Phase(Enum):
    DEPARTURE = PhaseData(
        name="departure",
        goal=(
            f"Town must choose a remaining player's home to surveil."
            f"\nThe SPY must choose a remaining player's home to bug or pretend to surveil."
        ),
    )
    ACTION = PhaseData(
        name="action",
        goal=(
            f"Town with power roles may choose to use their ability on the house they chose to visit."
            f"\nThe SPY may choose to bug said house."
        ),
    )
    DISCUSSION = PhaseData(
        name="discussion",
        goal=(
            f"Town must share and scrutinize alibis to identify and vote out the SPY."
            f"\nThe SPY must blend in and avoid suspicion."
        ),
    )

#---------------------------------------------------------------------------------------------------------------
#   PLAYERS
#---------------------------------------------------------------------------------------------------------------

class PlayerData(BaseModel):
    # Constants
    name: str
    description: str | None = None
    pronouns: str

    # Memory
    last_visited_name: str | None = None
    game_history: list[str] = []

    # Gamestate
    role: Role = Role.NEIGHBOR
    is_captured: bool = False
    is_bugged: bool = False
    is_action_consumed: bool = False
    discussion_turns_taken: int = 0

players = [
    PlayerData(
        name="Pepper",
        description='Pepper loathes her friends and is highly aggressive and angry.',
        pronouns="she/her",
    ),
    PlayerData(
        name="Nacho",
        description=None,
        pronouns="he/him",
    ),
    PlayerData(
        name="Waffles",
        description='Waffles is irrationally afraid and anxious of being lynched.',
        pronouns="he/him",
    ),
    PlayerData(
        name="Pickles",
        description='Pickles is bored and would rather skip discussion to vote right away.',
        pronouns="she/her",
    ),
    PlayerData(
        name="Peel",
        description='Peel is confused and distracted at all times.',
        pronouns="he/him",
    ),
]

def get_player_by_name(name):
    return next(p for p in players if p.name.lower() == name.lower())

#---------------------------------------------------------------------------------------------------------------
#   LOG
#---------------------------------------------------------------------------------------------------------------

def log(text):
    current_time = datetime.now().strftime("%H:%M:%S")
    output = f"[{current_time}] {text}"
    cleaned_output = " ".join(output.split())
    print(cleaned_output)

class ChatlogData(BaseModel):
    channel: str
    text: str

def log_chat(channel, text):
    log(f"<{channel}> {text}")
    chat_log.append(ChatlogData(channel=channel, text=text))

def log_game_history(player, text):
    player.game_history.append(f"Day {current_day}: {text}")

def get_internal_channel(player):
    return f"{player.name.lower()}-internal"

def get_known_chat(player):
    player_channels = [
        "public",
        get_internal_channel(player)
    ]
    known_chat = "\n\n".join(
        message.text
        for message in chat_log
        if message.channel in player_channels
    )
    return known_chat

#---------------------------------------------------------------------------------------------------------------
#   GAMESTATE TEXT
#---------------------------------------------------------------------------------------------------------------

def get_captured_players():
    return [player for player in players if player.is_captured]

def get_remaining_players():
    return [player for player in players if not player.is_captured]

def list_players():
    captured_players = get_captured_players()
    remaining_players = get_remaining_players()

    captured_names = ", ".join(f"{player.name} ({player.pronouns})" for player in captured_players) if captured_players else "None"
    remaining_names = ", ".join(f"{player.name} ({player.pronouns})" for player in remaining_players)

    list_plaintext = (f"Captured: {captured_names}\nRemaining: {remaining_names}")
    return list_plaintext

def oxford_join(items):
    if len(items) == 1:
        return items[0]
    elif len(items) == 2:
        return f"{items[0]} and {items[1]}"
    else:
        return f"{', '.join(items[:-1])}, and {items[-1]}"

def get_new_surveillance_log(player):
    visitors_by_homeowner_name = defaultdict(list)
    lv_name = player.last_visited_name

    for visitor in get_remaining_players():
        if visitor.last_visited_name:
            visitors_by_homeowner_name[visitor.last_visited_name].append(visitor)

    spotted_players = visitors_by_homeowner_name[lv_name]
    spotted_players = [sp for sp in spotted_players if sp != player]

    if len(spotted_players) > 0:
        spotted_players_names = [sp.name for sp in spotted_players]
        spotted_players_plaintext = oxford_join(spotted_players_names)
        new_log = f"Surveilled {lv_name}'s house and spotted {spotted_players_plaintext} nearby"
    else:
        new_log = f"Surveilled {lv_name}'s house and spotted no one nearby"

    return new_log

#---------------------------------------------------------------------------------------------------------------
#   AI GENERATION
#---------------------------------------------------------------------------------------------------------------

def get_character_reminder(player):
    return (
        f"\n\nYou are writing dialog for a player named {player.name}, who's playing a game of Neighbors with friends."
        f"{f"\n{player.description}" if player.description else ""}"
        f"\n{player.name} is a {player.role.value.name}"
        f"{" (NOT SPY)" if player.role.value.is_town else ""}."
    )

def get_game_reminder(player):
    return (
        f"It is currently the {current_phase.value.name} phase of Day {current_day}."
        f"\n{current_phase.value.goal}"
        f"\n\n{list_players()}"
        f"{f"\n\n{player.name}'s history:\n" if len(player.game_history) > 0 else ""}"
        f"{"\n".join(player.game_history)}"
    )

def get_system_prompt(player):
    return (
        f"{game_rules}"
        f"{get_character_reminder(player)}"
        f"\n\n{get_game_reminder(player)}"
    )

def get_user_prompt(player, instructions):
    return (
        f"The story is as follows:"
        f"\n\n{get_known_chat(player)}"
        f"\n\n{instructions}"
    )

def stitch_prompt(player, instructions):
    return [
        {"role": "system", "content": get_system_prompt(player)},
        {"role": "user", "content": get_user_prompt(player, instructions)},
    ]

def generate_parsed(player, instructions, response_model):
    response = ollama.chat(
        model="llama3.1:8b",
        messages=stitch_prompt(player, instructions),
        format=response_model.model_json_schema(),
        options={"num_ctx": 4096}
    )
    parsed_response = response_model.model_validate_json(response.message.content)
    return parsed_response

#---------------------------------------------------------------------------------------------------------------
#   DEPARTURE PHASE
#---------------------------------------------------------------------------------------------------------------

def get_destination_response_model(player):
    house_dict = {rp.name.upper(): rp.name for rp in get_remaining_players() if rp.name != player.name}
    House = StrEnum("House", house_dict)

    DestinationResponse = create_model(
        "DestinationResponse",
        writer_reasoning=(str, ...),
        internal_monologue=(str, ...),
        destination=(House, ...),
    )

    return DestinationResponse

def prompt_player_departure(player):
    log(f"Prompt for {player.name}'s destination")

    DestinationResponse = get_destination_response_model(player)
    internal_channel = get_internal_channel(player)

    parsed_response = generate_parsed(
        player,
        f"As writer, write {player.name} choosing where to go next.",
        DestinationResponse
    )
    chosen_homeowner_name = parsed_response.destination

    # log_chat("writer", parsed_response.writer_reasoning)
    # log_chat(internal_channel, f"{player.name} thought: {parsed_response.internal_monologue}")
    log_chat(internal_channel, f"{player.name} chose to surveil {chosen_homeowner_name}'s house.")

    player.last_visited_name = chosen_homeowner_name

def departure_phase():
    log("Start departure phase")

    global current_phase
    current_phase = Phase.DEPARTURE

    log_chat("public", "All players are sent out to investigate their neighbors. No one is home today.")

    for player in get_remaining_players():
        prompt_player_departure(player)

    for player in get_remaining_players():
        log_game_history(player, get_new_surveillance_log(player))

#---------------------------------------------------------------------------------------------------------------
#   ACTION PHASE
#---------------------------------------------------------------------------------------------------------------

class ActionResponse(BaseModel):
    writer_reasoning: str
    use_action: bool

def prompt_player_action(player):
    log(f"Prompt for {player.name}'s action")

    # Choose action
    instructions = (
        f"As writer, decide whether {player.name} should use their action. Consider their goal as {player.role.name}."
        f"\n{player.role.value.action_description}"
    )
    parsed_response = generate_parsed(player, instructions, ActionResponse)
    # log_chat("writer", parsed_response.writer_reasoning)

    # Execute action
    internal_channel = get_internal_channel(player)

    if player.role == Role.SPY:
        lv_name = player.last_visited_name
        target = get_player_by_name(lv_name)

        if parsed_response.use_action:
            target.is_bugged = True
            log_chat(internal_channel, f"{player.name} bugged {target.name}'s house.")
            log_game_history(player, f"Bugged {target.name}'s house.")
        else:
            log_chat(internal_channel, f"{player.name} chose not to bug {target.name}'s house.")

def action_phase():
    log("Start action phase")

    global current_phase
    current_phase = Phase.ACTION

    for player in get_remaining_players():
        if player.role.value.has_action:
            prompt_player_action(player)

#---------------------------------------------------------------------------------------------------------------
#   DISCUSSION PHASE
#---------------------------------------------------------------------------------------------------------------

class UrgencyResponse(BaseModel):
    # reasoning: str
    urgency: float = Field(ge=MIN_URGENCY, le=MAX_URGENCY)

    @field_validator("urgency", mode="before")
    @classmethod
    def clamp_urgency(cls, v):
        if isinstance(v, (int, float)):
            return max(MIN_URGENCY, min(MAX_URGENCY, float(v)))
        return v

def prompt_player_urgency(player):
    instructions = (
        f"On a scale of {MIN_URGENCY} to {MAX_URGENCY}, how urgently should {player.name} speak next?"
        f"\nConsider {player.name}'s motives and knowledge and explain."
    )
    parsed_response = generate_parsed(player, instructions, UrgencyResponse)
    urgency = parsed_response.urgency

    return urgency

def get_next_speaker():
    log("Prompt for next speaker")

    urgency_index = defaultdict(int)
    for player in players:
        if player.discussion_turns_taken >= MAX_DISCUSSION_TURNS:
            continue
        if player.name == last_speaker_name:
            continue
        urgency = prompt_player_urgency(player)
        if urgency >= URGENCY_REQUIREMENT:
            urgency_index[player.name] = urgency

    if not urgency_index:
        log("No next speaker")
        return None

    # log("Player urgencies: " + " | ".join(f"{name} ({urgency})" for name, urgency in urgency_index.items()))

    next_speaker_name = max(urgency_index, key=urgency_index.get)
    next_speaker = get_player_by_name(next_speaker_name)
    return next_speaker

# Thanks AI for the list
DiscussionAction = Literal[
    # Attack
    "report/claim",
    "question/probe",
    "accuse/push",
    # Defend
    "defend/explain",
    # Heal
    "support/de-escalate/redirect",
]

class SpeechResponse(BaseModel):
    writer_speculation: str
    action: DiscussionAction
    internal_monologue: str
    speech: str

def prompt_player_discussion(player):
    log(f"Prompt for {player.name}'s discussion")

    internal_channel = get_internal_channel(player)
    parsed_response = generate_parsed(
        player,
        f"As writer, write {player.name}'s thought process and next words.",
        SpeechResponse
    )

    # log_chat("writer", parsed_response.writer_reasoning)
    # log_chat(internal_channel, f"{player.name} thought: {parsed_response.internal_monologue}")
    log(f"{player.name} wants to {parsed_response.action}")
    log_chat("public", f"{player.name} said: {parsed_response.speech}")
    
    return parsed_response

def reset_discussion_turns_taken():
    for player in players:
        player.discussion_turns_taken = 0

def discussion_phase():
    log("Start discussion phase")

    global current_phase
    global last_speaker_name

    current_phase = Phase.DISCUSSION
    reset_discussion_turns_taken()

    log_chat("public", "The day passes, and all the neighbors are gathered at the station to discuss.")

    while True:
        next_speaker = get_next_speaker()
        if next_speaker:
            prompt_player_discussion(next_speaker)
            next_speaker.discussion_turns_taken += 1
            last_speaker_name = next_speaker.name
        else:
            break

#---------------------------------------------------------------------------------------------------------------
#   OTHER GAME FUNCTIONS
#---------------------------------------------------------------------------------------------------------------

def assign_roles():
    spy = random.choice(players)
    spy.role = Role.SPY
    log(f"{spy.name} is SPY")

#---------------------------------------------------------------------------------------------------------------
#   GAME SEQUENCE
#---------------------------------------------------------------------------------------------------------------

log("Start game")
assign_roles()
current_day += 1
log_chat("public", f"Day {current_day} begins.")
departure_phase()
action_phase()
discussion_phase()

#---------------------------------------------------------------------------------------------------------------
#   DEBUG
#---------------------------------------------------------------------------------------------------------------

def debug():
    player = players[0]
    debug_message = (
        f"\n\n--------------- SYSTEM PROMPT ---------------"
        f"\n\n{get_system_prompt(player)}"
        f"\n\n---------------- USER PROMPT ----------------"
        f"\n\n{get_user_prompt(player, "[instructions go here]")}"
    )
    print(debug_message.replace("\\n", "\n"))

debug()