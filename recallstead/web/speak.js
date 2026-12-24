// Reading aloud, only with voices that run on this device. Other voices would send the words away.
import {announce, el} from "./page.js";

const speech = window.speechSynthesis;

function voices() {
  return new Promise(done => {
    const here = () => speech.getVoices().filter(voice => voice.localService === true);
    if (speech.getVoices().length) return done(here());
    const late = setTimeout(() => done(here()), 1500);  // some browsers need a moment to find them
    speech.addEventListener("voiceschanged", () => { clearTimeout(late); done(here()); }, {once: true});
  });
}

export function stopReading() { speech?.cancel(); }

/** A button that reads what words() gives, and stops when it is pressed again. */
export function readButton(words) {
  const say = el("p", {class: "hint", role: "status"});
  let turn = 0;
  const idle = () => { made.textContent = "Read aloud"; };
  const made = el("button", {type: "button", onclick: async () => {
    const mine = ++turn;
    if (made.textContent !== "Read aloud") { stopReading(); return idle(); }
    made.textContent = "Stop reading";
    const found = speech ? await voices() : [];
    if (mine !== turn) return;
    if (!found.length) {
      idle();
      say.textContent = "This browser has no voice that runs on this device. Reading aloud would send your words away, so it is not done. You can add a voice in the settings of your device.";
      return;
    }
    const language = navigator.language, voice = found.find(each => each.lang.replace("_", "-") === language) || found.find(each => each.lang.slice(0, 2) === language.slice(0, 2))
      || found.find(each => each.default) || found[0];
    const parts = words().match(/[^.!?\n]{1,220}(?:[.!?]+|\n|\s|$)|\S{1,220}/g) || [];  // some browsers stop in long pieces
    stopReading();
    const next = () => {
      if (mine !== turn || !made.isConnected) return;
      const part = parts.shift();
      if (part === undefined) { idle(); announce("Done reading."); return; }
      if (!part.trim()) return next();
      const saying = new SpeechSynthesisUtterance(part);
      saying.voice = voice;
      saying.lang = voice.lang;
      saying.onend = next;
      saying.onerror = event => { if (mine === turn) { idle(); if (!["canceled", "interrupted"].includes(event.error)) say.textContent = "The voice of this device did not work."; } };
      speech.speak(saying);
    };
    next();
  }}, "Read aloud");
  return [made, say];
}
