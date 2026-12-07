from dataclasses import dataclass, field, asdict
from pydantic import BaseModel, create_model
from typing import Literal, get_args
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from enum import Enum
import random
import ollama
import json

game_rules = Path("GAME_RULES.md").read_text(encoding="utf-8")

#---------------------------------------------------------------------------------------------------------------
#   STRUCTURES
#---------------------------------------------------------------------------------------------------------------

OllamaRole = Literal["user", "system", "assistant"]

class Role(Enum):
    NEIGHBOR = {"name": "NEIGHBOR", "is_town": True}
    SPY = {"name": "SPY", "is_town": False}

@dataclass
class Player:
    # Constants
    name: str
    persona: str
    pronouns: str

    # Gamestate
    role: Role = Role.NEIGHBOR
    last_homeowner_name_visited: str = None
    is_captured: bool = False
    is_bugged: bool = False
    is_action_consumed: bool = False
    chat_history: list = field(default_factory=list)

class SpeechResponse(BaseModel):
    internal_monologue: str
    speech: str

def get_destination_response_model(player):
    house_dict = {rp.name.upper(): rp.name for rp in get_remaining_players() if rp.name != player.name}
    HouseEnum = Enum("HouseEnum", house_dict)
    DestinationResponse = create_model(
        "DestinationResponse",
        internal_monologue=(str, ...),
        destination=(HouseEnum, ...),
    )

    return DestinationResponse

#---------------------------------------------------------------------------------------------------------------
#   GENERAL HELPER FUNCTIONS
#---------------------------------------------------------------------------------------------------------------

def log(text):
    current_time = datetime.now().strftime("%H:%M:%S")
    output = f"[{current_time}] {text}"
    cleaned_output = " ".join(output.split())
    print(cleaned_output)

def get_captured_players():
    return [player for player in players if player.is_captured]

def get_remaining_players():
    return [player for player in players if not player.is_captured]

def generate_parsed(player, response_model):
    response = ollama.chat(
        model="llama3.1:8b",
        messages=player.chat_history,
        format=response_model.model_json_schema(),
        options={"num_ctx": 4096}
    )
    parsed_response = response_model.model_validate_json(response.message.content)
    return parsed_response

#---------------------------------------------------------------------------------------------------------------
#   FIXED CHARACTER PROMPTS
#---------------------------------------------------------------------------------------------------------------

FIXED_PROMPTS = {
    "GOAL_DISCUSSION_TOWN": "Share your whereabouts and findings, scrutinize others, and vote out the top SPY suspect.",
    "GOAL_DISCUSSION_SPY": "Blend in, avoid suspicion, and eliminate everyone without getting caught.",

    "GOAL_DEPARTURE_TOWN": "Choose a remaining player's house to investigate.",
    "GOAL_DEPARTURE_SPY": "Choose a remaining player's house to bug or pretend to investigate.",

    "NO_HOUSE_VISITED": "You did not visit a house today.",
}

players = [
    Player(
        name="Pepper",
        persona='For your character personality, speak in this tone: "I HATE EVERYONE!"',
        pronouns="she/her",
    ),
    Player(
        name="Nacho",
        persona=None, # Default personality
        pronouns="he/him",
    ),
    Player(
        name="Waffles",
        persona='For your character personality, speak in this tone: "PLEASE DONT VOTE ME PLEASE!!!"',
        pronouns="he/him",
    ),
    Player(
        name="Pickles",
        persona='For your character personality, speak in this tone: "Im bored. Lets just get this over with."',
        pronouns="she/her",
    ),
    Player(
        name="Peel",
        persona='For your character personality, speak in this tone: "Hmm, what did you say? I like bananas. Bananas are all I care about."',
        pronouns="he/him",
    ),
]

#---------------------------------------------------------------------------------------------------------------
#   CHAT HISTORY FUNCTIONS
#---------------------------------------------------------------------------------------------------------------

def add_history(player, role, text, skip_log=False):
    if role not in get_args(OllamaRole):
        raise ValueError(f"Invalid role: {role}")

    if not skip_log:
        log(f"Add history ({player.name}): <{role}> {text}")

    if isinstance(text, str):
        player.chat_history.append({"role": role, "content": text})
    elif isinstance(text, list):
        player.chat_history.append({"role": role, "content": "\n".join(text)})
    else:
        raise TypeError(f"Invalid type for **text**: {type(text)}")

def add_history_all(text, role):
    log(f"[Broadcast]: <{role}> {text}")
    for player in players:
        add_history(player, role, text, True)

def add_history_all_as_player(text, player):
    log(f"[Broadcast]: <{player.name}> {text}")
    for listener in players:
        if listener == player:
            add_history(listener, "assistant", text, True)
        else:
            add_history(listener, "user", f"{player.name} said: {text}", True)

#---------------------------------------------------------------------------------------------------------------
#   REMINDER HELPER FUNCTIONS
#---------------------------------------------------------------------------------------------------------------

def get_discussion_goal(player):
    if player.role.value["is_town"]:
        return FIXED_PROMPTS["GOAL_DISCUSSION_TOWN"]
    else:
        return FIXED_PROMPTS["GOAL_DISCUSSION_SPY"]

def get_departure_goal(player):
    if player.role.value["is_town"]:
        return FIXED_PROMPTS["GOAL_DEPARTURE_TOWN"]
    else:
        return FIXED_PROMPTS["GOAL_DEPARTURE_SPY"]

#---------------------------------------------------------------------------------------------------------------
#   REMINDER FUNCTIONS
#---------------------------------------------------------------------------------------------------------------

def get_identity_reminder(player):
    reminder_lines = [
        f"You are playing a game of Neighbors as {player.name}.",
        player.persona,
        f"You are a {player.role.value['name']}" + (" (NOT SPY)" if player.role.value["is_town"] else "") + ".",
    ]
    reminder = " ".join(line for line in reminder_lines if line)
    return reminder

def get_gamestate_reminder():
    captured_players = get_captured_players()
    remaining_players = get_remaining_players()

    captured_names = ", ".join(f"{player.name} ({player.pronouns})" for player in captured_players) if captured_players else "None"
    remaining_names = ", ".join(f"{player.name} ({player.pronouns})" for player in remaining_players)

    reminder = (f"Captured: {captured_names}\nRemaining: {remaining_names}")
    return reminder

def get_spotting_reminder(player):
    player_last_visited = player.last_homeowner_name_visited
    if not player_last_visited:
        return FIXED_PROMPTS["NO_HOUSE_VISITED"]
    
    visitors_by_house = defaultdict(list)
    for visitor in get_remaining_players():
        if visitor.last_homeowner_name_visited:
            visitors_by_house[visitor.last_homeowner_name_visited].append(visitor)
            
    nearby_players = visitors_by_house[player_last_visited]
    if len(nearby_players) > 1:
        other_visitor_names = [v.name for v in nearby_players if v.name != player.name]
        spotted_str = " + ".join(other_visitor_names)
        return f"On the way to the station from {player_last_visited}'s house, you spotted {spotted_str} nearby."
    else:
        return f"You spotted no one near {player_last_visited}'s house and went to the station."

#---------------------------------------------------------------------------------------------------------------
#   PROMPT FUNCTIONS
#---------------------------------------------------------------------------------------------------------------

def prompt_player_departure(player):
    log(f"Prompt {player.name} for destination")

    DestinationResponse = get_destination_response_model(player)

    parsed_response = generate_parsed(player, DestinationResponse)
    destination_homeowner_name = parsed_response.destination.value

    add_history(player, "assistant", parsed_response.internal_monologue)
    add_history(player, "assistant", f"I visited {destination_homeowner_name}.")

    player.last_homeowner_name_visited = destination_homeowner_name

def prompt_player_speech(player):
    log(f"Prompt {player.name} for speech")

    parsed_response = generate_parsed(player, SpeechResponse)

    add_history(player, "assistant", parsed_response.internal_monologue)
    add_history_all_as_player(parsed_response.speech, player)
    
    return parsed_response

#---------------------------------------------------------------------------------------------------------------
#   GAME FUNCTIONS
#---------------------------------------------------------------------------------------------------------------

def announce_rules():
    log("Announce game rules")
    announcement = f"Here are the rules of Neighbors:\n\n{game_rules}"
    add_history_all(announcement, "system")

def assign_roles():
    spy = random.choice(players)
    spy.role = Role.SPY

#---------------------------------------------------------------------------------------------------------------
#   GAME PHASES
#---------------------------------------------------------------------------------------------------------------

def init_phase():
    log("Start init phase")
    assign_roles()
    announce_rules()

def departure_phase():
    log("Start departure phase")

    for player in get_remaining_players():
        add_history(player, "system", [
            get_identity_reminder(player),
            get_gamestate_reminder(),
            get_departure_goal(player),
        ])

        prompt_player_departure(player)

def discussion_phase():
    log("Start discussion phase")
    add_history_all("All neighbors were gathered at the station to discuss.", "system")

    for player in get_remaining_players():
        add_history(player, "system", [
            get_identity_reminder(player),
            get_gamestate_reminder(),
            get_spotting_reminder(player),
            get_discussion_goal(player),
        ])

        prompt_player_speech(player)

#---------------------------------------------------------------------------------------------------------------
#   GAME SEQUENCE
#---------------------------------------------------------------------------------------------------------------

init_phase()
add_history_all("It is Day 1 with no prior information.", "system")
departure_phase()
discussion_phase()

#---------------------------------------------------------------------------------------------------------------
#   DEBUG
#---------------------------------------------------------------------------------------------------------------

def custom_serializer(obj):
    if isinstance(obj, Enum):
        return obj.name
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")

json_output = json.dumps(
    [asdict(p) for p in players], 
    default=custom_serializer, 
    indent=4
)

print(json_output)