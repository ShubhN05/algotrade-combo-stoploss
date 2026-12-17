// The alert rings like an alarm clock: quick beeps for one second, then five quiet seconds.
export const REPEAT_MS = 6000;
export const BELL_GAP_MS = 1000;                    // a bell that rings for a few seconds: one chime after another
const PITCHES = [1046.5, 1318.5];                     // two notes, taken in turn
const BEEPS = 8, SPACING = 0.125, LENGTH = 0.11, LOUDNESS = 0.22;

export function chime(audio, start) {
  for (let i = 0; i < BEEPS; i++) {
    const tone = audio.createOscillator(), volume = audio.createGain(), at = start + i * SPACING;
    tone.type = "triangle";                           // clear, without the harshness of a siren
    tone.frequency.value = PITCHES[i % 2];
    volume.gain.setValueAtTime(0, at);
    volume.gain.linearRampToValueAtTime(LOUDNESS, at + 0.008);
    volume.gain.setValueAtTime(LOUDNESS, at + LENGTH - 0.02);
    volume.gain.linearRampToValueAtTime(0, at + LENGTH);
    tone.connect(volume).connect(audio.destination);
    tone.start(at);
    tone.stop(at + LENGTH);
  }
}
