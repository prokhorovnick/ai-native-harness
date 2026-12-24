import test from "node:test";
import assert from "node:assert/strict";
import { forecast } from "../src/index.mjs";

test("известный город", () => assert.equal(forecast("Moscow").city, "Moscow"));
test("пустой город", () => assert.throws(() => forecast(" ")));
