"""The key, played as a brave face.

Someone he loved has come to give back his key, and says they are moving away.
Wants: for them to stay. Hides: that he still hoped, behind good manners. Turns: on "happy", when the smile fails him.
"""
from perform import Take


def take(voice):
    t = Take(voice, seed=21, hair={"top": 7, "sides": 3, "curl": 0.35})
    t.camera(distance=60).beat("They hold out his key").feel("sad", 0.8, over=0.1).mask("warm", 1.2, over=0.1)
    t.look(7, -17).head(bend=5, over=0.1).hold(0.7)
    t.look(0, 0).head(lean=3, over=0.5)
    t.say("You didn't have to bring it back. {light}You could have *mailed* it.", breath=0.3,
          light=lambda: t.react("nod", 0.5).head(lean=-3, twist=3),
          direct="Friendly and a little too bright, a warm polite smile in the voice, hiding nerves.")
    t.listen(1.5)
    t.beat("They are moving away").react("flinch", 0.6).stare(2.6).feel("sad", 1.4, over=0.5)
    t.mask("warm", 0.3, over=0.5).head(lean=-2, over=0.9).hold(0.9).react("swallow").hold(0.9)
    t.beat("He is glad for them, out loud").mask("joy", 0.75, over=0.3).head(bend=-3, over=0.3)
    t.say("No. That's *great*. I'm {crack}happy for you.", breath=0.3,
          crack=lambda: t.unmask(over=0.45).look(-9, -13).head(bend=5, twist=-4, over=0.7),
          direct="Forced cheerfulness. He starts bright and encouraging, but his voice thins and nearly "
                 "breaks on the last words.")
    t.react("tremble", 0.8).hold(1.3)
    t.beat("He asks them to stay, the only way he can").mask("warm", 0.55, over=0.8).look(0, -1).head(bend=2, lean=4)
    t.camera(distance=52)
    t.say("Keep the key. In case you {hope}forget something.", breath=0.45, effort=0.9,
          hope=lambda: t.stare(2.5).feel("fear", 0.35, over=0.6),
          direct="Quiet and tender, almost a whisper, trying to sound casual while asking them not to go.")
    t.beat("No answer").hold(0.5).unmask(over=0.7).feel("sad", 1.5, over=0.7).hold(0.9).look(6, -16).hold(1.1)
    return t.camera(distance=49)
