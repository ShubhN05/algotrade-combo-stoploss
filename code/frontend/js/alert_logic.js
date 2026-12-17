// Which alerts to show and how loudly. No screen code here, so it can be tested.
const MAX_AGE = 12 * 3600;
// kind, headline, colour, makes sound, seconds of bell. Sound only for a level that is hit or prices not working.
// No bell seconds: the sound repeats until you press "I have seen this". With them: the bell rings that long, then stops.
const KINDS = [
  ["fired", "RULE FIRED", "red", true],
  ["exit", "EXIT NOT COMPLETE", "red", true],
  ["still", "EXIT NOT COMPLETE", "red", true],      // the reminder that repeats
  ["lost", "NOT PROTECTED", "red", true],
  ["feed", "WEBSOCKET NOT WORKING", "red", true, 5],
  ["test", "TEST ALARM", "amber", true],
  ["check", "CHECK NOW", "amber", false],
  ["login", "LOGGED OUT", "amber", false],
  ["done", "EXIT DONE", "green", false],
  ["back", "PRICES BACK", "green", false],
  ["feedback", "WEBSOCKET BACK", "green", false],
];
const ENDS = { lost: "back", feed: "feedback", exit: "done", still: "done" };   // what makes it old news

// Alerts not yet acknowledged in this browser, oldest first. Yesterday's are left in Activity.
// "quiet" holds the exits whose reminders you have already seen.
export const fresh = (alerts, seen, now, quiet = []) => alerts
  .filter((a) => a.id > seen && now - a.ts <= MAX_AGE && !(a.kind === "still" && quiet.includes(a.about)))
  .sort((a, b) => a.id - b.id);

// The quiet list after "I have seen this": only unfinished exits go on it, the latest 50.
export function quietened(shown, quiet) {
  const stuck = shown.filter((a) => (a.kind === "exit" || a.kind === "still") && a.about).map((a) => a.about);
  return [...new Set([...quiet, ...stuck])].slice(-50);
}

export function headline(list) {
  const over = (a) => list.some((later) => later.kind === ENDS[a.kind] && later.id > a.id
    && (later.about ?? null) === (a.about ?? null));      // only the same exit can end its own warning
  const live = list.filter((a) => !over(a));
  const [, title, tone, loud, bell = null] = KINDS.find(([kind]) => live.some((a) => a.kind === kind))
    ?? KINDS.find(([kind]) => kind === "check");
  return { title, tone, loud, bell };
}
