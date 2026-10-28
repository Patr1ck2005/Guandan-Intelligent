// Exercise the shipped functions against a delayed network response.
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const ctx = vm.createContext({console, setTimeout, clearTimeout,
  confirm: () => true,
  document: {addEventListener() {}, getElementById: () => ({style:{}})},
  window: {}});
vm.runInContext(fs.readFileSync('guandan/ui/web/static/game.js', 'utf8'), ctx);
vm.runInContext(`
  debugMode = false; showWinRate = false;
  render = () => {}; clearPlayZones = () => {};
  var release;
  var gameApi = {getState: () => new Promise(r => {release = r}),
                 newGame: async () => ({marker:'new', state_revision:1})};
  var oldPoll = fetchState();
`, ctx);
(async () => {
  await vm.runInContext('newGame()', ctx);
  vm.runInContext("release({marker:'old', state_revision:99})", ctx);
  await vm.runInContext('oldPoll', ctx);
  assert.equal(vm.runInContext('gameState.marker', ctx), 'new');
  assert.equal(vm.runInContext('acceptState({state_revision:0}, stateEpoch)', ctx), false);
  console.log('PASS: late old-game response and older revisions are rejected');
})();
