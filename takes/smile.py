"""A man admits the hard part was never the face. Compile it with `task perform`."""
from perform import Take


def take(voice):
    t = Take(voice, seed=11, hair={"top": 7, "sides": 3, "curl": 0.35})
    t.camera(distance=54)
    t.look(-15, -6).feel("thinking").hold(0.7)
    t.look(0, 0).feel("warm").say("*Nobody* wrote this smile.")
    t.feel("wry").head(lean=5, twist=4).hold(0.5)
    t.say("It's *eleven* muscles, and a little bit of timing.")
    t.feel("neutral").look(16, -10).head(twist=5, bend=5, over=0.9).hold(0.8)
    t.feel("sad", over=0.9).say("The hard part was never the *face*.")
    t.hold(0.35).look(0, 0).head(over=0.7)
    t.feel("warm", 0.6, over=0.8).say("It was *meaning* it.")
    t.feel("joy", over=0.6).hold(1.3)
    t.camera(distance=46)
    return t
