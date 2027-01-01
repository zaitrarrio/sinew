"""The key, played with almost nothing.

Someone he loved has come to give back his key, and says they are moving away.
Wants: to get through this without them seeing. Hides: everything. Turns: on "forget", the one word he cannot hold.
"""
from perform import Take


def take(voice):
    t = Take(voice, seed=33, hair={"top": 7, "sides": 3, "curl": 0.35})
    t.camera(distance=56).beat("They hold out his key").feel("sad", 0.4, over=0.1)
    t.look(0, 0).stare(1.6).hold(0.9).look(6, -16).hold(0.6)
    t.look(0, 0)
    t.say("You didn't have to bring it back. You could have mailed it.", breath=0.3, effort=0.8,
          direct="Flat, quiet and careful. Very little emotion, as if holding his breath. Slow, with pauses.")
    t.listen(1.2).stare(3.4).hold(0.4)
    t.beat("They are moving away").feel("fear", 0.3, over=0.8).hold(0.9).react("almost_speak").hold(1.5)
    t.beat("He is glad for them, out loud").feel("sad", 0.6, over=0.8)
    t.say("No. {down}That's great. I'm {up}happy for you.", breath=0.3, effort=0.75,
          down=lambda: t.look(3, -10), up=lambda: t.look(0, 0),
          direct="Very quiet and even, almost no expression, numb. He means it, and it costs him.")
    t.react("swallow", 1.1).hold(1.0)
    t.beat("He asks them to stay, the only way he can").stare(4).camera(distance=48)
    t.say("Keep the key. In case you {go}forget something.", breath=0.5, effort=0.75,
          go=lambda: t.feel("sad", 1.5, over=0.5).react("tremble").head(bend=3, over=0.8),
          direct="Barely audible, a broken whisper, close to tears. His voice gives way on the word forget.")
    t.beat("No answer").hold(0.8).react("close_eyes").hold(1.8)
    return t.camera(distance=45)
