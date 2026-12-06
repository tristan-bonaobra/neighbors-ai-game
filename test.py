from dataclasses import dataclass, field
from pydantic import BaseModel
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

class PlayerResponse(BaseModel):
    thought: str
    speech: str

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

#--------------------------------------------------------------------------------------------------
#   CHAT FUNCTIONS
#--------------------------------------------------------------------------------------------------

def seed_system_prompts():
    for player in players:
        prompt = (
            f"You are playing a game of Neighbors."
            f"\n\n{game_rules}"
            f"\n\nYour name is {player.name}."
            f"\n\nYou are a {player.role.value['name']}."
        )

        if player.persona:
            prompt += f"{player.persona}\n"
            
        player.chat_history += [{"role": "system", "content": prompt}]

def tell_player(player, text):
    player.chat_history.append({"role": "user", "content": text})

def prompt_player(player):
    response = ollama.chat(
        model="llama3.2:3b",
        messages=player.chat_history,
        format=PlayerResponse.model_json_schema(),
    )

    parsed_response = PlayerResponse.model_validate_json(response.message.content)
    player.chat_history.append({"role": "assistant", "content": parsed_response.thought})
    broadcast(parsed_response.speech, player.name)
    return parsed_response

def broadcast(text, speaker_name):
    for player in players:
        if player.name == speaker_name:
            tell_player(player, f"You said: {text}")
        else:
            tell_player(player, f"{speaker_name} said: {text}")
    
#--------------------------------------------------------------------------------------------------
#   GAME FUNCTIONS
#--------------------------------------------------------------------------------------------------

def assign_roles():
    spy = random.choice(players)
    spy.role = Role.SPY

def get_captured_players():
    return [player for player in players if player.is_captured]

def get_remaining_players():
    return [player for player in players if not player.is_captured]

def remind_gamestate():
    captured_players = get_captured_players()
    remaining_players = get_remaining_players()

    captured_names = ", ".join(player.name for player in captured_players) if captured_players else "None"
    remaining_names = ", ".join(player.name for player in remaining_players)

    announcement = (
        f"\n\nCaptured: {captured_names}"
        f"\n\nRemaining: {remaining_names}"
        f"Discuss and identify the SPY."
    )

    for player in remaining_players:
        tell_player(player, announcement)

#--------------------------------------------------------------------------------------------------
#   GAME PHASES
#--------------------------------------------------------------------------------------------------

def discussion_phase():
    remind_gamestate()

    for player in get_remaining_players():
        reply = prompt_player(player)
        print(f"[{player.name} ({player.role.value['name']}) thinks]: {reply.thought}")
        print(f"[{player.name} says]: {reply.speech}\n")

#--------------------------------------------------------------------------------------------------
#   GAME SEQUENCE
#--------------------------------------------------------------------------------------------------

assign_roles()
seed_system_prompts()
discussion_phase()