"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const directory = require("../static/js/pincode-directory.js");

const statesPayload = [{ name: "RAJASTHAN", slug: "rajasthan", districtCount: 33, officeCount: 401 }];
const statePayload = {
  name: "RAJASTHAN",
  slug: "rajasthan",
  districtCount: 1,
  districts: [{ name: "JODHPUR", slug: "jodhpur", officeCount: 1 }]
};
const districtPayload = {
  state: "RAJASTHAN",
  stateSlug: "rajasthan",
  district: "JODHPUR",
  districtSlug: "jodhpur",
  offices: [{ officeName: "Utwaliya BO", officeType: "BO", deliveryStatus: "Delivery", pincode: "342314", latitude: null, longitude: null }]
};
const pincodePayload = {
  state: "RAJASTHAN",
  district: "JODHPUR",
  offices: [{ officeName: "Jodhpur HO", officeType: "HO", deliveryStatus: "Delivery", latitude: null, longitude: null }]
};

function response(payload, ok = true, status = 200) {
  return { ok, status, json: async () => payload };
}

test("validates PIN codes and builds encoded API URLs using the dataset slug convention", () => {
  assert.equal(directory.validatePincode("342001"), "342001");
  assert.equal(directory.slugify("  Jammu & Kashmir  "), "jammu-kashmir");
  assert.equal(directory.stateUrl("Rajasthan"), directory.API_BASE + "/states/rajasthan.json");
  assert.equal(directory.districtUrl("Rajasthan", "Jodhpur Rural"), directory.API_BASE + "/districts/rajasthan/jodhpur-rural.json");
  assert.equal(directory.pincodeUrl("342001"), directory.API_BASE + "/pincodes/342001.json");
  assert.throws(() => directory.validatePincode("34201"), /6-digit/);
  assert.throws(() => directory.validatePincode("34200A"), /6-digit/);
  assert.throws(() => directory.stateUrl("---"), /valid state/);
  assert.throws(() => directory.districtUrl("Rajasthan", "   "), /valid district/);
});

test("parses the states array, state object, district office array, and pincode object shapes", () => {
  assert.deepEqual(directory.parseStates(statesPayload), statesPayload);
  assert.deepEqual(directory.parseState(statePayload), statePayload);
  assert.deepEqual(directory.parseDistrict(districtPayload), districtPayload);
  assert.deepEqual(directory.parsePincode(pincodePayload), pincodePayload);
  assert.throws(() => directory.parseStates({ states: statesPayload }), /unexpected states response/);
  assert.throws(() => directory.parseState([statePayload]), /unexpected state response/);
  assert.throws(() => directory.parseDistrict({ ...districtPayload, offices: null }), /unexpected district response/);
  assert.throws(() => directory.parsePincode({ ...pincodePayload, offices: [null] }), /unexpected PIN code response/);
});

test("keeps nullable coordinates and accepts optional office fields being absent", () => {
  const office = { officeName: "Example BO", latitude: null, longitude: null };
  assert.deepEqual(directory.parsePincode({ state: "STATE", district: "DISTRICT", offices: [office] }).offices[0], office);
  assert.deepEqual(directory.parseDistrict({ state: "STATE", district: "DISTRICT", offices: [{ pincode: "123456" }] }).offices, [{ pincode: "123456" }]);
});

test("chooses a named non-BO post office for the city and ignores BO or incomplete records", () => {
  const selected = directory.cityOffice([
    { officeName: "Branch One BO", officeType: "BO" },
    { officeName: "Jodhpur HO", officeType: "HO" },
    { officeName: "Other SO", officeType: "SO" }
  ]);
  assert.equal(selected.officeName, "Jodhpur HO");
  assert.equal(directory.cityOffice([{ officeName: "Unknown office" }, { officeType: "HO" }]), null);
  assert.equal(directory.cityOffice([{ officeName: "Branch One BO", officeType: " bo " }]), null);
});

test("returns empty results as empty arrays for each endpoint shape", () => {
  assert.deepEqual(directory.parseStates([]), []);
  assert.deepEqual(directory.parseState({ name: "EMPTY", slug: "empty", districts: [] }).districts, []);
  assert.deepEqual(directory.parseDistrict({ state: "EMPTY", district: "EMPTY", offices: [] }).offices, []);
  assert.deepEqual(directory.parsePincode({ state: "EMPTY", district: "EMPTY", offices: [] }).offices, []);
});

test("client fetches and parses all four endpoints, and caches successful requests", async () => {
  const calls = [];
  const client = directory.createClient(async (url) => {
    calls.push(url);
    if (url.endsWith("/states.json")) return response(statesPayload);
    if (url.endsWith("/states/rajasthan.json")) return response(statePayload);
    if (url.endsWith("/districts/rajasthan/jodhpur.json")) return response(districtPayload);
    return response(pincodePayload);
  });
  assert.deepEqual(await client.states(), statesPayload);
  assert.deepEqual(await client.state("Rajasthan"), statePayload);
  assert.deepEqual(await client.district("Rajasthan", "Jodhpur"), districtPayload);
  assert.deepEqual(await client.pincode("342001"), pincodePayload);
  await client.pincode("342001");
  assert.equal(calls.length, 4);
});

test("does not parse a non-2xx response and reports a clear HTTP error", async () => {
  let parsed = false;
  const client = directory.createClient(async () => ({ ok: false, status: 404, json: async () => { parsed = true; return {}; } }));
  await assert.rejects(client.state("No Such State"), /HTTP 404/);
  assert.equal(parsed, false);
});

test("reports network failures and malformed JSON distinctly", async () => {
  const networkClient = directory.createClient(async () => { throw new Error("offline"); });
  await assert.rejects(networkClient.states(), /could not be reached/);
  const jsonClient = directory.createClient(async () => ({ ok: true, status: 200, json: async () => { throw new Error("bad json"); } }));
  await assert.rejects(jsonClient.pincode("342001"), /invalid JSON/);
  const malformedClient = directory.createClient(async () => response({ state: "RAJASTHAN", district: "JODHPUR", offices: null }));
  await assert.rejects(malformedClient.pincode("342001"), /unexpected PIN code response/);
});

test("deduplicates concurrent requests for the same URL", async () => {
  let callCount = 0;
  let finish;
  const client = directory.createClient(() => {
    callCount += 1;
    return new Promise((resolve) => { finish = resolve; });
  });
  const first = client.pincode("342001");
  const second = client.pincode("342001");
  assert.equal(callCount, 1);
  finish(response(pincodePayload));
  assert.deepEqual(await first, pincodePayload);
  assert.deepEqual(await second, pincodePayload);
});
