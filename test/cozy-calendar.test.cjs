const test = require('node:test');
const assert = require('node:assert/strict');
const { dateKey, untilMidnight } = require('../public/cozy-calendar');

test('366 distinct month-day keys, with ordinary dates stable across years', () => {
  const days = new Set();
  for (const day = new Date(2024, 0, 1); day.getFullYear() === 2024; day.setDate(day.getDate() + 1)) {
    days.add(dateKey(day));
  }
  assert.equal(days.size, 366);
  assert(days.has('02-29'));
  assert.equal(dateKey(new Date(2025, 2, 1)), '03-01');
});

test('next midnight follows the device clock at a month or year boundary', () => {
  assert.equal(untilMidnight(new Date(2024, 1, 29, 23, 59, 59)), 1000);
  assert.equal(untilMidnight(new Date(2024, 11, 31, 23, 59, 59, 500)), 500);
});
