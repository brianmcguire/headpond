"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { planBudget } = require("../headpond/static/planner.js");

test("retry allowance rounds down, total attempts round up", () => {
  assert.deepEqual(planBudget("50.00", "1000", "10"), {
    attempts: 1100, perAttempt: "0.045454545", perRequest: "0.05",
  });
  assert.deepEqual(planBudget("1", "3", "1"), {
    attempts: 4, perAttempt: "0.25", perRequest: "0.333333333",
  });
});

test("zero budget, no retries and all retries", () => {
  assert.deepEqual(planBudget("0", "10", "0"), {attempts: 10, perAttempt: "0.00", perRequest: "0.00"});
  assert.deepEqual(planBudget("0.000000001", "1", "100"), {
    attempts: 2, perAttempt: "0.00", perRequest: "0.000000001",
  });
  assert.equal(planBudget("999999", "1", "0").perRequest, "999999.00");
});

test("invalid inputs do not produce a usable allowance", () => {
  for (const budget of ["", "-1", "1.0000000001", "1e3", "999999.01"]) {
    assert.throws(() => planBudget(budget, "10", "10"));
  }
  for (const volume of ["0", "1.5", "1000000000"]) assert.throws(() => planBudget("5", volume, "0"));
  for (const retry of ["1.5", "-1", "101", ""]) assert.throws(() => planBudget("5", "10", retry));
});
