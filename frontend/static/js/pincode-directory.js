(function (root, factory) {
  "use strict";
  var directory = factory();
  if (typeof module === "object" && module.exports) module.exports = directory;
  if (root) root.PincodeDirectory = directory;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  var API_BASE = "https://aniket-thapa.github.io/india-pincode-api";

  /**
   * @typedef {{name:string, slug:string, districtCount?:number, officeCount?:number}} StateSummary
   * @typedef {{name:string, slug:string, officeCount?:number}} DistrictSummary
   * @typedef {{officeName?:string, officeType?:string, deliveryStatus?:string, circleName?:string, regionName?:string, divisionName?:string, latitude?:number|null, longitude?:number|null, stateName?:string, districtName?:string, pincode?:string}} PostOffice
   * @typedef {{name:string, slug:string, districtCount?:number, districts:DistrictSummary[]}} StateResult
   * @typedef {{state:string, stateSlug?:string, district:string, districtSlug?:string, offices:PostOffice[]}} DistrictResult
   * @typedef {{state:string, district:string, offices:PostOffice[]}} PincodeResult
   */

  function object(value) {
    return Boolean(value) && typeof value === "object" && !Array.isArray(value);
  }

  function slugify(value) {
    return String(value == null ? "" : value)
      .trim()
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "");
  }

  function requireSlug(value, label) {
    var slug = slugify(value);
    if (!slug) throw new Error("Enter a valid " + label + ".");
    return encodeURIComponent(slug);
  }

  function validatePincode(value) {
    var pincode = String(value == null ? "" : value).trim();
    if (!/^\d{6}$/.test(pincode)) throw new Error("Enter a valid 6-digit PIN code.");
    return pincode;
  }

  function statesUrl() {
    return API_BASE + "/states.json";
  }

  function stateUrl(state) {
    return API_BASE + "/states/" + requireSlug(state, "state") + ".json";
  }

  function districtUrl(state, district) {
    return API_BASE + "/districts/" + requireSlug(state, "state") + "/" + requireSlug(district, "district") + ".json";
  }

  function pincodeUrl(pincode) {
    return API_BASE + "/pincodes/" + encodeURIComponent(validatePincode(pincode)) + ".json";
  }

  function malformed(label) {
    throw new Error("The postal directory returned an unexpected " + label + " response. Please try again later.");
  }

  /** @param {unknown} payload @returns {StateSummary[]} */
  function parseStates(payload) {
    if (!Array.isArray(payload) || payload.some(function (row) {
      return !object(row) || typeof row.name !== "string" || typeof row.slug !== "string";
    })) malformed("states");
    return payload;
  }

  /** @param {unknown} payload @returns {StateResult} */
  function parseState(payload) {
    if (!object(payload) || typeof payload.name !== "string" || typeof payload.slug !== "string" || !Array.isArray(payload.districts)) malformed("state");
    if (payload.districts.some(function (row) { return !object(row) || typeof row.name !== "string" || typeof row.slug !== "string"; })) malformed("state");
    return payload;
  }

  /** @param {unknown} payload @returns {DistrictResult} */
  function parseDistrict(payload) {
    if (!object(payload) || typeof payload.state !== "string" || typeof payload.district !== "string" || !Array.isArray(payload.offices)) malformed("district");
    if (payload.offices.some(function (office) { return !object(office); })) malformed("district");
    return payload;
  }

  /** @param {unknown} payload @returns {PincodeResult} */
  function parsePincode(payload) {
    if (!object(payload) || typeof payload.state !== "string" || typeof payload.district !== "string" || !Array.isArray(payload.offices)) malformed("PIN code");
    if (payload.offices.some(function (office) { return !object(office); })) malformed("PIN code");
    return payload;
  }

  function cityOffice(offices) {
    if (!Array.isArray(offices)) return null;
    return offices.find(function (office) {
      return object(office) && typeof office.officeName === "string" && office.officeName.trim() &&
        typeof office.officeType === "string" && office.officeType.trim().toUpperCase() !== "BO";
    }) || null;
  }

  function createClient(fetchImpl) {
    var fetcher = fetchImpl || (typeof fetch === "function" ? fetch.bind(globalThis) : null);
    if (!fetcher) throw new Error("Fetch is not available in this browser.");
    var cache = new Map();
    var pending = new Map();

    async function get(url, parser, signal) {
      if (cache.has(url)) return cache.get(url);
      if (pending.has(url)) return pending.get(url);
      var request = (async function () {
        var response;
        try {
          response = await fetcher(url, { method: "GET", signal: signal });
        } catch (error) {
          if (error && error.name === "AbortError") throw error;
          throw new Error("The postal directory could not be reached. Check your connection and try again.");
        }
        if (!response || !response.ok) {
          var status = response && Number(response.status);
          throw new Error(status ? "The postal directory request failed (HTTP " + status + "). Please try again." : "The postal directory request failed. Please try again.");
        }
        var payload;
        try {
          payload = await response.json();
        } catch (error) {
          throw new Error("The postal directory returned invalid JSON. Please try again later.");
        }
        return parser(payload);
      })();
      pending.set(url, request);
      try {
        var result = await request;
        cache.set(url, result);
        return result;
      } finally {
        pending.delete(url);
      }
    }

    return {
      states: function (options) { return get(statesUrl(), parseStates, options && options.signal); },
      state: function (state, options) { return get(stateUrl(state), parseState, options && options.signal); },
      district: function (state, district, options) { return get(districtUrl(state, district), parseDistrict, options && options.signal); },
      pincode: function (pincode, options) { return get(pincodeUrl(pincode), parsePincode, options && options.signal); }
    };
  }

  return {
    API_BASE: API_BASE,
    slugify: slugify,
    validatePincode: validatePincode,
    statesUrl: statesUrl,
    stateUrl: stateUrl,
    districtUrl: districtUrl,
    pincodeUrl: pincodeUrl,
    parseStates: parseStates,
    parseState: parseState,
    parseDistrict: parseDistrict,
    parsePincode: parsePincode,
    cityOffice: cityOffice,
    createClient: createClient
  };
});
