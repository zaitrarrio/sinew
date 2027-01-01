"""The lines of smile.py, played as a breakdown. Written for recorded lines: see "Directing a performance"."""
from perform import Take


def take(voice):
    t = Take(voice, seed=4, hair={"top": 7, "sides": 3, "curl": 0.35})
    t.camera(distance=56)
    t.look(-14, -14).head(twist=3, bend=7, over=0.1).feel("sad", 1.2, over=0.2).hold(0.9)
    t.look(0, -2).head(bend=3, over=1.2)
    t.say("*Nobody* wrote this smile.", effort=0.9,
          direct="Barely above a whisper, hurt and bitter, holding back tears. Slow, with a tremble in his voice.")
    t.feel("wry", 1.3, over=0.3).look(9, 3).head(lean=6, twist=5, over=0.4).hold(0.35)
    t.look(0, 0).say("It's *eleven* muscles, and a little bit of timing.", breath=0.2,
                     direct="He mocks himself with a bitter, sarcastic half laugh, fast and tense, his anger rising.")
    t.feel("anger", over=0.2).head(bend=-4, over=0.25).camera(distance=50).hold(0.15)
    t.say("The *hard* part was never the *face*!", breath=0.25, effort=1.5,
          direct="A sudden outburst of anger and grief. He shouts, his voice cracking with pain.")
    t.hold(0.35).feel("sad", 1.6, over=0.8).look(12, -16).head(twist=3, bend=9, over=0.9).hold(0.5)
    t.look(0, -3).head(bend=5, lean=-3, over=0.8)
    t.say("[Sigh] It was *meaning* it.", breath=0, effort=0.9,
          direct="Utterly broken and exhausted, in tears, a trembling whisper after a heavy sigh.")
    t.hold(0.3).feel("warm", 0.5, over=0.9).hold(1.0)
    t.camera(distance=45)
    return t
