"""The key at full length: the brave face of `key_brave`, played with the whole body and the key itself.

Someone he loved has just put his key back in his hand, and says they are moving away.
Wants: for them to stay. Hides: that he still hoped, behind good manners. Turns: on "happy", when the smile fails him.
The key tells it: it lies in his palm, his hand closes on it at the news, and at the end he holds it out and nobody
takes it.
"""
from perform import Take

HAND = (-12, 120, 37)  # where his open palm is


def take(voice):
    t = Take(voice, seed=21, hair={"top": 7, "sides": 3, "curl": 0.35}, body="man", holds={"R": "key"})
    t.beat("His key, back in his hand").feel("sad", 0.8, over=0.1).mask("warm", 1.2, over=0.1)
    t.arm("R", "palm").hand("R", "open").pose(weight=-0.5)
    t.look(-14, -26).head(twist=-8, bend=17, over=0.1)
    t.camera(6, 36, 64, on=HAND).hold(1.7).camera(2, 34, 58)
    t.camera(17, 5, 385, on="body", cut=True).hold(0.5).look(0, 0).head(lean=3, over=0.6).hold(0.2)
    t.say("You didn't have to bring it back. {light}You could have *mailed* it.", breath=0.3,
          light=lambda: t.react("nod", 0.5).head(lean=-3, twist=3).arm("L", "open", 0.6, over=0.5),
          direct="Friendly and a little too bright, a warm polite smile in the voice, hiding nerves.")
    t.arm("L", "rest", over=0.9).pose(weight=0.3, over=1.2).listen(1.5)

    t.beat("They are moving away").camera(9, 5, 215, on="waist")
    t.react("flinch", 0.8).stare(2.9).feel("sad", 1.4, over=0.5)
    t.mask("warm", 0.3, over=0.5).head(lean=-2, over=0.9).hold(0.3)
    t.hand("R", "closed", over=0.5).hold(0.5).step(forward=-14).hold(0.5).react("swallow").hold(1.1)

    t.beat("He is glad for them, out loud").camera(7, 3, 200)
    t.mask("joy", 0.75, over=0.3).head(bend=-3, over=0.3).pose(spine_bend=-4, weight=0, over=0.5)
    t.say("No. {open}That's *great*. I'm {crack}happy for you.", breath=0.3,
          open=lambda: t.arm("L", "open", 0.9, over=0.45),
          crack=lambda: t.unmask(over=0.45).look(-9, -13).head(bend=5, twist=-4, over=0.7)
          .arm("L", "rest", over=1.1).arm("R", "palm", 0.8, over=1.1).pose(spine_bend=3, over=1.0),
          direct="Forced cheerfulness. He starts bright and encouraging, but his voice thins and nearly "
                 "breaks on the last words.")
    t.react("tremble", 0.8).hold(0.9).camera(4, 4, 150, on="chest").look(-14, -26).head(bend=15, twist=-9, over=0.7)
    t.hold(0.7).camera(6, 36, 64, on=HAND, cut=True).arm("R", "palm", over=0.5).hold(0.3)
    t.hand("R", "open", over=0.9).hold(1.2)

    t.beat("He asks them to stay, the only way he can").camera(2, 34, 60)
    t.camera(5, 9, 215, on="waist", cut=True)
    t.mask("warm", 0.55, over=0.8).look(0, -1).head(bend=2, lean=4).hold(0.3)
    t.step(forward=16).arm("R", "offer", over=1.0).pose(spine_bend=5, weight=0.3, over=1.0).hold(0.3)
    t.say("Keep the key. In case you {hope}forget something.", breath=0.45, effort=0.9,
          hope=lambda: t.stare(2.8).feel("fear", 0.35, over=0.6).arm("R", "offer", 1.12, over=0.6),
          direct="Quiet and tender, almost a whisper, trying to sound casual while asking them not to go.")

    t.beat("Nobody takes it").hold(1.4).camera(3, 9, 190).unmask(over=0.7).feel("sad", 1.5, over=0.9).hold(1.0)
    t.look(-13, -25).head(bend=14, twist=-6, over=0.9).hold(1.1)
    t.hand("R", "closed", 0.75, over=1.6).hold(0.5).arm("R", "palm", 0.7, over=2.0).hold(2.3)
    return t.camera(12, 5, 400, on="body").hold(0.8)
