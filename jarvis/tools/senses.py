"""Junior learning its owner's voice (the face is learned by the `eyes` tool)."""
from __future__ import annotations

import time

import numpy as np

from . import tool

SENTENCES = [
    "The quick brown fox jumps over the lazy dog while Junior keeps watch.",
    "I'm teaching my assistant exactly what my voice sounds like.",
    "Open my email, check the weather, and play some music for me.",
]


@tool("learn_my_voice",
      "Learn (or re-learn) the owner's voice so Junior recognises them and ignores other voices. Junior asks "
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


@tool("voice_status", "How well Junior knows the owner's voice, and how many phrases it has recognised.",
      group="self")
def voice_status(ctx):
    hud = ctx.extra.get("hud")
    if hud is None or hud.listener.vid is None:
        return "Voice recognition isn't available."
    v, st = hud.listener.vid, hud.listener.stats
    state = "knows your voice" if v.enrolled else "is still learning your voice (needs 3 samples)"
    return (f"Junior {state}: {len(v.prints)} samples. This session: {st.get('you', 0)} phrases in your voice, "
            f"{st.get('others', 0)} in other voices (ignored). Threshold {v.threshold}.")


@tool("listening",
      "Turn your ears on or off. on=false when the user tells you to stop listening to them / their voice "
      "(it stays off until they say or type 'start listening'); on=true to listen again.",
      {"on": {"type": "boolean"}}, ["on"], group="self")
def listening(ctx, on: bool):
    hud = ctx.extra.get("hud")
    if hud is None:
        return "Listening can only be changed while my orb is running."
    return hud.set_ears(bool(on))
