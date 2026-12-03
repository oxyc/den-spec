#!/usr/bin/env node

import assert from "node:assert/strict";
import { createCipheriv, createDecipheriv, createHash, createHmac } from "node:crypto";
import { readFile } from "node:fs/promises";
import { ml_kem768_x25519 as xwing } from "@noble/post-quantum/hybrid.js";

const PLAINTEXT_MAX = 1792;
const XWING_ENC_BYTES = 1120;
const TAG_BYTES = 16;
const SEALED_BYTES_MAX = XWING_ENC_BYTES + PLAINTEXT_MAX + TAG_BYTES;
const SEALED_BASE64URL_MAX = Math.ceil(SEALED_BYTES_MAX * 4 / 3);
const INFO = Buffer.from("den/playback-receipt/v2");
const SUITE_ID = Buffer.concat([
  Buffer.from("HPKE"),
  Buffer.from([0x64, 0x7a]), // X-Wing
  Buffer.from([0x00, 0x01]), // HKDF-SHA256
  Buffer.from([0x00, 0x02]), // AES-256-GCM
]);

function canonical(value) {
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  if (value !== null && typeof value === "object") {
    return `{${Object.keys(value).sort().map((key) => `${JSON.stringify(key)}:${canonical(value[key])}`).join(",")}}`;
  }
  return JSON.stringify(value);
}

function hkdfExtract(salt, inputKeyMaterial) {
  return createHmac("sha256", salt).update(inputKeyMaterial).digest();
}

function hkdfExpand(pseudorandomKey, info, length) {
  const blocks = [];
  let previous = Buffer.alloc(0);
  for (let counter = 1; Buffer.concat(blocks).length < length; counter += 1) {
    previous = createHmac("sha256", pseudorandomKey)
      .update(previous)
      .update(info)
      .update(Buffer.from([counter]))
      .digest();
    blocks.push(previous);
  }
  return Buffer.concat(blocks).subarray(0, length);
}

function labeledExtract(salt, label, inputKeyMaterial) {
  return hkdfExtract(salt, Buffer.concat([
    Buffer.from("HPKE-v1"), SUITE_ID, Buffer.from(label), inputKeyMaterial,
  ]));
}

function labeledExpand(pseudorandomKey, label, info, length) {
  const encodedLength = Buffer.alloc(2);
  encodedLength.writeUInt16BE(length);
  return hkdfExpand(pseudorandomKey, Buffer.concat([
    encodedLength, Buffer.from("HPKE-v1"), SUITE_ID, Buffer.from(label), info,
  ]), length);
}

function keySchedule(sharedSecret) {
  const empty = Buffer.alloc(0);
  const pskIdHash = labeledExtract(empty, "psk_id_hash", empty);
  const infoHash = labeledExtract(empty, "info_hash", INFO);
  const context = Buffer.concat([Buffer.from([0]), pskIdHash, infoHash]);
  const secret = labeledExtract(sharedSecret, "secret", empty);
  return {
    key: labeledExpand(secret, "key", context, 32),
    nonce: labeledExpand(secret, "base_nonce", context, 12),
  };
}

function seal(publicKey, plaintext, aad, randomness) {
  const { sharedSecret, cipherText: enc } = xwing.encapsulate(publicKey, randomness);
  const { key, nonce } = keySchedule(Buffer.from(sharedSecret));
  const cipher = createCipheriv("aes-256-gcm", key, nonce);
  cipher.setAAD(aad);
  const ciphertext = Buffer.concat([cipher.update(plaintext), cipher.final(), cipher.getAuthTag()]);
  return Buffer.concat([Buffer.from(enc), ciphertext]);
}

function open(secretKey, sealed, aad) {
  const enc = sealed.subarray(0, XWING_ENC_BYTES);
  const ciphertext = sealed.subarray(XWING_ENC_BYTES, -TAG_BYTES);
  const tag = sealed.subarray(-TAG_BYTES);
  const sharedSecret = xwing.decapsulate(enc, secretKey);
  const { key, nonce } = keySchedule(Buffer.from(sharedSecret));
  const decipher = createDecipheriv("aes-256-gcm", key, nonce);
  decipher.setAAD(aad);
  decipher.setAuthTag(tag);
  return Buffer.concat([decipher.update(ciphertext), decipher.final()]);
}

const vectors = JSON.parse(await readFile(new URL("../vectors/playback-receipts-v2.json", import.meta.url)));
const fixture = vectors.maximumIdentityReceipt;
const receipt = fixture.receipt;
const aadValue = Object.fromEntries(
  ["v", "household", "route", "binding", "generation", "kid", "id"].map((name) => [name, receipt[name]]),
);
const plaintext = Buffer.from(canonical(receipt));
const aad = Buffer.from(canonical(aadValue));

assert.equal(fixture.expected.plaintextBytes, PLAINTEXT_MAX);
assert.equal(fixture.expected.encBytes, XWING_ENC_BYTES);
assert.equal(fixture.expected.tagBytes, TAG_BYTES);
assert.equal(fixture.expected.sealedBytes, SEALED_BYTES_MAX);
assert.equal(fixture.expected.base64urlCharacters, SEALED_BASE64URL_MAX);
assert.equal(fixture.expected.maxDrainBytes, 104 * 1024);
assert.equal(plaintext.length, fixture.expected.plaintextBytes);
assert.equal(xwing.lengths.cipherText, fixture.expected.encBytes);
const secretKey = Buffer.alloc(xwing.lengths.seed, 0x42);
const { publicKey } = xwing.keygen(secretKey);
const kid = createHash("sha256").update(publicKey).digest("hex").slice(0, 32);
assert.equal(receipt.kid, kid);
const compatibilityAad = {
  binding: "b".repeat(32), generation: 3, household: "00000000000000000000000000000001",
  id: "94619420c64002287a3ad7ecad5dfa6b", kid,
  route: "d4b68422b2b00134a42a7a585c60a5ea", v: 2,
};
const compatibilityReceipt = {
  ...compatibilityAad, completed: false, durationSeconds: 2400, endedAt: 1790000000000,
  episode: 3, expiresAt: 1790604800000, positionSeconds: 2310, season: 2,
  title: { id: 1399, type: "tv" },
};
const compatibilityPlaintext = Buffer.from(canonical(compatibilityReceipt));
const compatibilitySealed = seal(
  publicKey, compatibilityPlaintext, Buffer.from(canonical(compatibilityAad)),
  Buffer.alloc(xwing.lengths.msgRand, 0x24),
);
const compatibilityEncoded = compatibilitySealed.toString("base64url");
assert.equal(compatibilitySealed.length, 1543);
assert.equal(
  createHash("sha256").update(compatibilityEncoded).digest("hex"),
  "c5fbeef0d947ffbffe5d122b7e4e186058dc0482181b11661c889ec5d70fbc55",
);
assert.deepEqual(
  open(secretKey, compatibilitySealed, Buffer.from(canonical(compatibilityAad))),
  compatibilityPlaintext,
);

const sealed = seal(publicKey, plaintext, aad, Buffer.alloc(xwing.lengths.msgRand, 0x24));
const encoded = sealed.toString("base64url");
assert.equal(sealed.length, fixture.expected.sealedBytes);
assert.equal(encoded.length, fixture.expected.base64urlCharacters);
assert.ok(101408 <= fixture.expected.maxDrainBytes);
assert.equal(encoded.includes("="), false);
assert.deepEqual(open(secretKey, Buffer.from(encoded, "base64url"), aad), plaintext);
assert.deepEqual(JSON.parse(open(secretKey, sealed, aad)), receipt);

console.log(`playback-receipts-v2: ${plaintext.length} plaintext + ${XWING_ENC_BYTES} enc + ${TAG_BYTES} tag = ${sealed.length} decoded / ${encoded.length} base64url; round trip valid`);
