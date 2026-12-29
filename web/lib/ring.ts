/** The ring a caller hears in India: two short bursts, then a pause. It plays until Asha joins.
 * If she needs longer, a recorded "please stay on the line" is played once in between. */
const HOLD_AFTER_MS = 6500;
const CYCLE_SECONDS = 3;

/** Call it inside the click, because browsers allow sound only then. Ringing begins with start(). */
export function makeRing() {
  const ctx = new AudioContext();
  void ctx.resume();
  const hold = new Audio("/please-hold.mp3");
  let ringing: ReturnType<typeof setInterval> | undefined, later: ReturnType<typeof setTimeout> | undefined;
  let over = false;
  const out = ctx.createGain();
  out.connect(ctx.destination);

  const burst = (at: number) => {
    const tone = ctx.createOscillator(), flutter = ctx.createOscillator(), depth = ctx.createGain(), volume = ctx.createGain();
    tone.frequency.value = 400; flutter.frequency.value = 25; depth.gain.value = 0.04;
    volume.gain.setValueAtTime(0, at);
    volume.gain.linearRampToValueAtTime(0.07, at + 0.02);
    volume.gain.setValueAtTime(0.07, at + 0.38);
    volume.gain.linearRampToValueAtTime(0, at + 0.4);
    // The flutter runs through its own gate, so the pauses are silent.
    const gate = ctx.createGain();
    gate.gain.setValueAtTime(0, at); gate.gain.setValueAtTime(1, at + 0.02); gate.gain.setValueAtTime(0, at + 0.38);
    flutter.connect(depth).connect(gate).connect(volume.gain);
    tone.connect(volume).connect(out);
    for (const o of [tone, flutter]) { o.start(at); o.stop(at + 0.42); }
  };
  const ring = () => { burst(ctx.currentTime + 0.02); burst(ctx.currentTime + 0.62); };
  const play = () => { if (over) return; clearInterval(ringing); ring(); ringing = setInterval(ring, CYCLE_SECONDS * 1000); };

  return {
    start() {
      play();
      later = setTimeout(() => {
        clearInterval(ringing);
        hold.onended = play;
        hold.play().catch(play);
      }, HOLD_AFTER_MS);
    },
    stop() {
      if (over) return;
      over = true;
      clearInterval(ringing); clearTimeout(later); hold.pause();
      out.gain.setTargetAtTime(0, ctx.currentTime, 0.02);  // no click at the end
      setTimeout(() => void ctx.close(), 200);
    },
  };
}
