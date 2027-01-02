"""The key, played as pride.

Someone he loved has come to give back his key, and says they are moving away.
Wants: to hurt them a little, so that they know. Hides: that it worked on him first. Turns: after "great", when the joke
runs out and he cannot look at them.
"""
from perform import Take


def take(voice):
    t = Take(voice, seed=8, hair={"top": 7, "sides": 3, "curl": 0.35})
    t.camera(orbit=-8, distance=60).beat("They hold out his key").feel("anger", 0.35, over=0.1)
    t.look(7, -17).head(twist=-9, bend=-2, over=0.1).hold(0.45).react("scoff").hold(0.5)
    t.feel("wry", 1.1, over=0.3).look(0, 0).head(twist=-6, lean=-4, bend=-4, over=0.4)
    t.say("You didn't have to bring it back. You could have *mailed* it.", breath=0.15,
          direct="Dry and sarcastic, cool and clipped, a bitter little smirk in the voice.")
    t.look(16, 4).head(twist=6, over=0.5).listen(0.8)
    t.look(0, 0).head(twist=0, bend=0, over=0.2).listen(0.7)
    t.beat("They are moving away").react("clench").feel("anger", 0.75, over=0.25).stare(1.8).hold(1.1)
    t.look(-17, -3).head(twist=-7, bend=-3, over=0.5).hold(0.5)
    t.beat("He is glad for them, out loud").feel("wry", 1.3, over=0.25).react("scoff", 0.8)
    t.say("No. {face}That's *great*. I'm {bite}happy for you.", breath=0.25, effort=1.15,
          face=lambda: t.look(0, 0).head(bend=-5, over=0.25),
          bite=lambda: t.feel("anger", 0.9, over=0.3).react("shake", 0.5),
          direct="Bitten off and angry, heavy with sarcasm, the hurt just underneath. He spits out the word great.")
    t.look(-15, -12).head(twist=-8, bend=4, over=0.6).hold(0.6).feel("sad", 1.1, over=0.9).react("close_eyes").hold(1.2)
    t.beat("He asks them to stay, the only way he can")
    t.say("Keep the key. {look}In case you forget something.", breath=0.3, effort=0.9,
          look=lambda: t.look(0, -3).head(twist=-3, bend=5, over=0.5),
          direct="The anger is gone. Gruff, low and reluctant, ashamed of himself, mumbling the last words.")
    t.beat("No answer").stare(1.4).react("swallow").hold(1.3).look(9, -15).head(twist=3, bend=8, over=0.7).hold(0.7)
    return t.camera(orbit=4, distance=52)
