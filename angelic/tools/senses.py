"""Angelic learning its owner's voice (the face is learned by the `eyes` tool)."""
from __future__ import annotations

import time

import numpy as np

from . import tool

SENTENCES = [
    "The quick brown fox jumps over the lazy dog while Angelic keeps watch.",
    "I'm teaching my assistant exactly what my voice sounds like.",
    "Open my email, check the weather, and play some music for me.",
]


@tool("learn_my_voice",
      "Learn (or re-learn) the owner's voice so Angelic recognises them and ignores other voices. Angelic asks "
      "them to read 3 short sentences aloud. reset=true forgets the old voiceprint first.",
      {"reset": {"type": "boolean"}}, group="self")
def learn_my_voice(ctx, reset: bool = False):
    hud = ctx.extra.get("hud")
    if hud is None or hud.listener.vid is None:
        return "Voice recognition isn't available (the voice model didn't load)."
    vid, ears = hud.listener.vid, hud.listener
    if reset:
        vid.forget()
    from ..hud.speak import chime
    got = 0
    for i, s in enumerate(SENTENCES, 1):
        hud.emit(type="reply", text=f"({i}/3) After the beep, please read: \u201c{s}\u201d")
        hud.speaker.say(f"After the beep, please read sentence {i}." if i > 1 else
                        "Let's learn your voice. After each beep, read the sentence on screen. Sentence one.")
        chime(True)
        hud.set_state("listening")
        audio = ears.capture(6.5)
        hud.set_state("thinking")
        loud = np.abs(audio.astype(np.float32)) > 900
        if audio.size == 0 or loud.mean() < 0.03:
            hud.speaker.say("I didn't hear that one clearly.")
            continue
        vid.learn(vid.embed(audio))
        got += 1
        time.sleep(0.2)
    if not got:
        return "I couldn't hear any of the sentences. Check the microphone and try again."
    ears.convo_until = 0
    return (f"Learned your voice from {got} new samples ({len(vid.prints)} in total). From now on I'll respond "
            f"to your voice and ignore other people's, and you can talk to me without saying my name when it's "
            f"clearly a request.")


@tool("guest_voice",
      "Learn the voice of ANOTHER person (family, friend) through your own ears: you ask them to read 3 sentences aloud. No recorder app, camera or file "
      "is needed. Guests can then only chat, ask questions, hear jokes, the time or a song: never files, apps, messages, settings or anything private. "
      "action: learn (needs name, and the person beside the laptop), forget (name), list.",
      {"action": {"type": "string", "enum": ["learn", "forget", "list"]}, "name": {"type": "string"}}, ["action"], group="self")
def guest_voice(ctx, action: str = "learn", name: str = ""):
    hud = ctx.extra.get("hud")
    if hud is None or not hasattr(hud, "guests"):
        return "Voices can only be learned in my on-screen mode."
    from ..hud import guests
    if action == "list":
        return "Guests whose voice I know: " + (", ".join(hud.guests.prints) or "nobody yet") + "."
    if not name:
        return "Whose voice? Say the name."
    if action == "forget":
        return f"I've forgotten {name}'s voice." if hud.guests.forget(name) else f"I don't know {name}'s voice."
    return guests.learn(hud, name)


@tool("listening",
      "Turn your ears on or off. on=false when the user tells you to stop listening to them / their voice "
      "(it stays off until they say or type 'start listening'); on=true to listen again.",
      {"on": {"type": "boolean"}}, ["on"], group="self")
def listening(ctx, on: bool):
    hud = ctx.extra.get("hud")
    if hud is None:
        return "Listening can only be changed while my orb is running."
    return hud.set_ears(bool(on))


@tool("clap_listening",
      "Hand claps and finger snaps wake you, built into your ears (never write a skill for that). mode: also = a clap or your name, only = you listen to nothing until they clap or snap, "
      "off. times = how many in a row (2 is best; 1 mistakes other noises). learn = they clap and snap after a beep and you adjust to their sound: when you miss it.",
      {"mode": {"type": "string", "enum": ["also", "only", "off", "learn"]}, "times": {"type": "integer"}}, ["mode"], group="self")
def clap_listening(ctx, mode: str, times: int = 0):
    hud = ctx.extra.get("hud")
    if hud is None or not hasattr(hud, "set_claps"):
        return "Claps can only be heard while my orb is running."
    if mode == "learn":
        from ..hud import claps
        return claps.learn(hud)
    return hud.set_claps(mode, times if times in (1, 2, 3) else 0)
