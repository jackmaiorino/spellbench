"use strict";

// The planner never runs the bot, reads a local path or transmits a selection.
const options = document.getElementById("options");
const repeat = document.getElementById("repeat");
const copy = document.getElementById("copy");
const command = document.getElementById("command");
const count = document.getElementById("count");
const note = document.getElementById("note");
const opponents = Array.from(options.querySelectorAll('[name="opponent"]'));
const decks = Array.from(options.querySelectorAll('[name="deck"]'));
const limit = Number(options.dataset.limit);

function renderPlan() {
  const selectedBots = opponents.filter(o => o.checked);
  const selectedDecks = decks.filter(d => d.checked);
  const pairs = selectedBots.length * selectedDecks.length * Number(repeat.value);
  count.textContent = (2 * pairs) + " games";
  const error = pairs === 0 ? "Select at least one deck and one opponent."
    : pairs > limit ? "Reduce the selection to " + limit + " pairs or fewer." : "";
  count.toggleAttribute("data-error", !!error);
  note.toggleAttribute("data-error", !!error);
  copy.disabled = !!error;
  copy.textContent = "Copy command";
  command.parentNode.hidden = !!error;
  if (error) {
    note.textContent = error;
    command.textContent = "";
    return;
  }
  note.textContent = "Replace python my_bot.py with your bot command. Keep the client open until it saves the result.";
  const args = ["python", "practice_client.py"];
  if (selectedBots.length !== 1 || selectedBots[0].value !== "heuristic") {
    selectedBots.forEach(o => args.push("--opponent", o.value));
  }
  if (selectedDecks.length === decks.length) {
    args.push("--suite");
  } else if (selectedDecks.length !== 1 || selectedDecks[0].value !== "Burn") {
    selectedDecks.forEach(d => args.push("--deck", d.value));
  }
  if (Number(repeat.value) > 1) args.push("--repeat", repeat.value);
  command.textContent = args.concat(["--", "python", "my_bot.py"]).join(" ");
}

function preset(all) {
  opponents.forEach(o => { o.checked = o.defaultChecked; });
  decks.forEach(d => { d.checked = all || d.defaultChecked; });
  repeat.value = "1";
  renderPlan();
}

options.addEventListener("change", renderPlan);
document.getElementById("quick").addEventListener("click", () => preset(false));
document.getElementById("suite").addEventListener("click", () => preset(true));
copy.addEventListener("click", async () => {
  const text = command.textContent;
  if (!text || copy.disabled) return;
  try {
    await navigator.clipboard.writeText(text);
    if (text === command.textContent) copy.textContent = "Copied";
  } catch {
    note.textContent = "Select the command above to copy it manually.";
  }
});
renderPlan();
copy.hidden = !navigator.clipboard;
document.querySelector(".presets").hidden = false;
options.hidden = false;
