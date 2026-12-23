// Run with node --test test_calendar.js. The app should display civil dates
// without moving them a day in time zones east of UTC.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const source = fs.readFileSync(__dirname + "/web/app.js", "utf8");
const context = vm.createContext({
  document: { querySelector: () => ({ addEventListener() {} }), querySelectorAll: () => [] },
});
vm.runInContext(source, context);
test("calendar days stay fixed across time zones", () => {
  const original = process.env.TZ;
  try {
    for (const zone of ["Asia/Kolkata", "Pacific/Auckland", "America/Los_Angeles", "UTC"]) {
      process.env.TZ = zone;
      const expected = new Intl.DateTimeFormat(undefined, {
        year: "numeric", month: "short", day: "numeric", timeZone: "UTC"
      }).format(new Date(Date.UTC(2000, 1, 29)));
      assert.equal(context.formatEventDate("2000-02-29"), expected, zone);
      assert.equal(context.formatEventDate("1789"), "1789");
    }
  } finally {
    if (original === undefined) delete process.env.TZ;
    else process.env.TZ = original;
  }
});
