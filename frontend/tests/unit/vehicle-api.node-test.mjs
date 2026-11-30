import assert from "node:assert/strict";
import { test } from "node:test";
import { buildVehicleFormData, emptyVehicleForm, validateVehicleForm } from "../../src/lib/vehicle-api.ts";

const vehicle = {
  ...emptyVehicleForm,
  plate: "AB1234",
  brand: "Ford",
  model: "Transit",
  photo: new File(["photo"], "truck.png", { type: "image/png" }),
};

test("vehicle limits are required and respect kg and m³ precision", () => {
  assert.deepEqual(validateVehicleForm(vehicle), {
    maximumWeight: "Ingresa el peso máximo (kg).",
    maximumVolume: "Ingresa el volumen máximo (m³).",
  });
  assert.ok(validateVehicleForm({ ...vehicle, maximumWeight: "1.001", maximumVolume: "0" }).maximumWeight);
  assert.ok(validateVehicleForm({ ...vehicle, maximumWeight: "1", maximumVolume: "0.0001" }).maximumVolume);
  assert.deepEqual(validateVehicleForm({ ...vehicle, maximumWeight: "100.01", maximumVolume: "1.001" }), {});
});

test("vehicle registration sends both limits and still omits an empty year", () => {
  const data = buildVehicleFormData({ ...vehicle, maximumWeight: " 100.01 ", maximumVolume: " 1.001 " });
  assert.equal(data.get("maximum_weight"), "100.01");
  assert.equal(data.get("maximum_volume"), "1.001");
  assert.equal(data.has("year"), false);
});
