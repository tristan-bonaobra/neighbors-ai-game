from pydantic import BaseModel, create_model
from dataclasses import dataclass, field
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from enum import Enum
import random
import ollama

game_rules = Path("GAME_RULES.md").read_text(encoding="utf-8")

#---------------------------------------------------------------------------------------
#   STRUCTURES
#---------------------------------------------------------------------------------------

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
    thought_reasoning: str
    speech: str

def get_destination_response_model(player):
    house_dict = {rp.name.upper(): rp.name for rp in get_remaining_players() if rp.name != player.name}
    HouseEnum = Enum("HouseEnum", house_dict)
    DestinationResponse = create_model(
        "DestinationResponse",
        thought_reasoning=(str, ...),
        destination=(HouseEnum, ...),
    )

    return DestinationResponse

#--------------------------------------------------------------------------------------------------
#   CHARACTER PROMPTS
#--------------------------------------------------------------------------------------------------

players = [
    Player(
        name="Pepper",
        persona="You absolutely loathe your neighbors and make it very clear that you are angry.",
        pronouns="she/her",
    ),
    Player(
        name="Nacho",
        persona=None, # Default personality
        pronouns="he/him",
    ),
    Player(
        name="Waffles",
        persona="You are irrationally afraid and emotional over the possibility of being lynched.",
        pronouns="he/him",
    ),
    Player(
        name="Pickles",
        persona="You are unbothered and unparticipative and would rather skip to the vote.",
        pronouns="she/her",
    ),
    Player(
        name="Peel",
        persona="You really like bananas. You want to be voted out, so that you can go back to eating bananas.",
        pronouns="he/him",
    ),
]

#---------------------------------------------------------------------------------------
#   GENERAL HELPER FUNCTIONS
#---------------------------------------------------------------------------------------

def log(text):
    current_time = datetime.now().strftime("%H:%M:%S")
    output = f"[{current_time}] {text}"
    cleaned_output = " ".join(output.split())
    print(cleaned_output)

def get_captured_players():
    return [player for player in players if player.is_captured]

def get_remaining_players():
    return [player for player in players if not player.is_captured]

#--------------------------------------------------------------------------------------------------
#   AI HELPER / TEMPLATE FUNCTIONS
#--------------------------------------------------------------------------------------------------

def get_goal_prompt(player):
    if player.role.value["is_town"]:
        return "Identify and vote out the SPY before all neighbors are captured."
    else:
        return "Blend in, avoid suspicion, and eliminate everyone without getting caught."

def store_response(player, text):
    player.chat_history.append({"role": "assistant", "content": text})

def generate_parsed_response_from_player(player, response_model):
    response = ollama.chat(
        model="llama3.2:3b",
        messages=player.chat_history,
        format=response_model.model_json_schema(),
        options={"num_ctx": 4096}
    )
    parsed_response = response_model.model_validate_json(response.message.content)
    return parsed_response

#--------------------------------------------------------------------------------------------------
#   AI PROMPT FUNCTIONS
#--------------------------------------------------------------------------------------------------

def prompt_player_departure(player):
    log(f"Prompted {player.name} for destination")

    DestinationResponse = get_destination_response_model(player)

    parsed_response = generate_parsed_response_from_player(player, DestinationResponse)
    destination_homeowner_name = parsed_response.destination.value

    log(f"{player.name} ({player.role.value['name']}) thought: {parsed_response.thought_reasoning}")
    log(f"{player.name} ({player.role.value['name']}) chose to visit {destination_homeowner_name}")

    store_response(player, parsed_response.thought_reasoning)
    store_response(player, f"I choose to visit {destination_homeowner_name}.")
    player.last_homeowner_name_visited = destination_homeowner_name

def prompt_player_speech(player):
    log(f"Prompted {player.name} for speech")

    parsed_response = generate_parsed_response_from_player(player, SpeechResponse)
    store_response(player, parsed_response.thought_reasoning)
    log(f"{player.name} ({player.role.value['name']}) thought: {parsed_response.thought_reasoning}")
    broadcast(parsed_response.speech, player) # The speaker remembers their words this way
    return parsed_response

#--------------------------------------------------------------------------------------------------
#   CHAT FUNCTIONS
#--------------------------------------------------------------------------------------------------

def tell_player(player, text, skip_log=False):
    player.chat_history.append({"role": "user", "content": text})

    if not skip_log:
        log(f"[Told {player.name}] {text}")

def broadcast(text, speaker=None):
    for player in players:
        if speaker is None:
            tell_player(player, text, True)
        elif player.name == speaker.name:
            tell_player(player, f"You said: {text}", True)
        else:
            tell_player(player, f"{speaker.name} said: {text}", True)

    if speaker:
        log(f"{speaker.name} ({speaker.role.value['name']}) said: {text}")
    else:
        log(f"[Broadcast] {text}")

def sanity_check(player):
    message = (
        f"You are {player.name}."
        f"\nYou are a {player.role.value['name']}."
        f"\n{get_goal_prompt(player)}"
    )
    if player.persona: message += f"\n{player.persona}"
    tell_player(player, message)

#--------------------------------------------------------------------------------------------------
#   GAME FUNCTIONS
#--------------------------------------------------------------------------------------------------

def seed_system_prompts():
    for player in players:
        system_prompt = (
            f"You are playing a game of Neighbors."
            f"\n\n{game_rules}"
        )
            
        player.chat_history += [{"role": "system", "content": system_prompt}]

def assign_roles():
    spy = random.choice(players)
    spy.role = Role.SPY

def remind_gamestate():
    captured_players = get_captured_players()
    remaining_players = get_remaining_players()

    captured_names = ", ".join(f"{player.name} ({player.pronouns})" for player in captured_players) if captured_players else "None"
    remaining_names = ", ".join(f"{player.name} ({player.pronouns})" for player in remaining_players)

    announcement = (
        f"\n\nCaptured: {captured_names}"
        f"\n\nRemaining: {remaining_names}"
    )

    broadcast(announcement)

#--------------------------------------------------------------------------------------------------
#   GAME PHASES
#--------------------------------------------------------------------------------------------------

def init_phase():
    log("Init phase started")
    assign_roles()
    seed_system_prompts()

def departure_phase():
    log("Departure phase started")

    remaining_players = get_remaining_players()
    for player in remaining_players:
        if player.role.value["is_town"]:
            tell_player(player, "As TOWN, you must choose a player's house to investigate.")
        else:
            tell_player(player, "As SPY, you must choose a player's house to bug or pretend to investigate.")

        prompt_player_departure(player)

def spotting_phase():
    log("Spotting phase started")
    
    visitors_by_house = defaultdict(list)

    for player in get_remaining_players():
        if player.last_homeowner_name_visited:
            visitors_by_house[player.last_homeowner_name_visited].append(player)
            
    for homeowner_name, visitors in visitors_by_house.items():
        if len(visitors) > 1:
            for player in visitors:
                other_visitor_names = [v.name for v in visitors if v.name != player.name]
                spotted_str = " + ".join(other_visitor_names)
                tell_player(player, f"On the way to {homeowner_name}'s house, you spotted {spotted_str} nearby.")
        else:
            tell_player(visitors[0], f"You spotted no one near {homeowner_name}'s house.")

def discussion_phase():
    log("Discussion phase started")
    broadcast("The neighbors gather to exchange information. Whom did you bump into during your investigation?")
    for player in get_remaining_players():
        sanity_check(player)
        prompt_player_speech(player)

#--------------------------------------------------------------------------------------------------
#   GAME SEQUENCE
#--------------------------------------------------------------------------------------------------

init_phase()
remind_gamestate()
broadcast("It is Day 1 with no prior information.")
departure_phase()
spotting_phase()
discussion_phase()