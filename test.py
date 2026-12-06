from pydantic import BaseModel, create_model
from dataclasses import dataclass, field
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
    is_captured: bool = False
    is_bugged: bool = False
    is_ability_consumed: bool = False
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
]

#---------------------------------------------------------------------------------------
#   GENERAL HELPER FUNCTIONS
#---------------------------------------------------------------------------------------

def log(text):
    current_time = datetime.now().strftime("%H:%M:%S")
    print(f"[{current_time}]: {text}")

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
    )
    parsed_response = response_model.model_validate_json(response.message.content)
    return parsed_response

#--------------------------------------------------------------------------------------------------
#   AI PROMPT FUNCTIONS
#--------------------------------------------------------------------------------------------------

def prompt_player_destination(player):
    log(f"Prompted {player.name} for destination")

    DestinationResponse = get_destination_response_model(player)

    tell_player(player, "Time to investigate. Choose a remaining player's house to visit.")
    parsed_response = generate_parsed_response_from_player(player, DestinationResponse)
    destination_homeowner_name = parsed_response.destination.value

    log(f"{player.name} ({player.role.value['name']}) thought: {parsed_response.thought_reasoning}")
    log(f"{player.name} ({player.role.value['name']}) chose to visit {destination_homeowner_name}")

    store_response(player, parsed_response.thought_reasoning)
    store_response(player, f"I choose to visit {destination_homeowner_name}.")

    return destination_homeowner_name

def prompt_player_speech(player):
    log(f"Prompted {player.name} for speech")

    parsed_response = generate_parsed_response_from_player(player, SpeechResponse)
    broadcast(parsed_response.speech, player.name) # The speaker remembers their words this way

    log(f"{player.name} ({player.role.value['name']}) thought: {parsed_response.thought_reasoning}")
    log(f"{player.name} ({player.role.value['name']}): {parsed_response.speech}\n")

    store_response(player, parsed_response.thought_reasoning)
    
    return parsed_response

#--------------------------------------------------------------------------------------------------
#   CHAT FUNCTIONS
#--------------------------------------------------------------------------------------------------

def tell_player(player, text):
    player.chat_history.append({"role": "user", "content": text})

def broadcast(text, speaker_name):
    for player in players:
        if player.name == speaker_name:
            tell_player(player, f"You said: {text}")
        else:
            tell_player(player, f"{speaker_name} said: {text}")

#--------------------------------------------------------------------------------------------------
#   GAME FUNCTIONS
#--------------------------------------------------------------------------------------------------

def seed_system_prompts():
    for player in players:
        prompt = (
            f"You are playing a game of Neighbors."
            f"\n{game_rules}"
            f"\nYou are {player.name}."
            f"\nYou are a {player.role.value['name']}."
            f"\n{get_goal_prompt(player)}\n"
        )

        if player.persona:
            prompt += f"{player.persona}"
            
        player.chat_history += [{"role": "system", "content": prompt}]

def assign_roles():
    spy = random.choice(players)
    spy.role = Role.SPY

def remind_gamestate():
    captured_players = get_captured_players()
    remaining_players = get_remaining_players()

    captured_names = ", ".join(player.name for player in captured_players) if captured_players else "None"
    remaining_names = ", ".join(player.name for player in remaining_players)

    announcement = (
        f"\n\nCaptured: {captured_names}"
        f"\n\nRemaining: {remaining_names}"
        f"The neighbors gather to discuss."
    )

    for player in remaining_players:
        tell_player(player, announcement)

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
    destinations = {}

    for player in remaining_players:
        target_name = prompt_player_destination(player)
        destinations[player.name] = target_name

    return destinations

def discussion_phase():
    log("Discussion phase started")

    for player in get_remaining_players():
        prompt_player_speech(player)

#--------------------------------------------------------------------------------------------------
#   GAME SEQUENCE
#--------------------------------------------------------------------------------------------------

init_phase()
remind_gamestate()
departure_phase()