// A steady beat from a background worker: browsers slow down the timers of hidden tabs,
// which would delay alerts.
setInterval(() => postMessage(1), 600);
