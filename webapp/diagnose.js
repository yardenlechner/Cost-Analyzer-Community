/* Shared streaming SMF framing and header checks for Studio workers. */
"use strict";
const CHUNK = 1024 * 1024, MAX_KEYS = 4096;
const u16 = (bytes, offset) => bytes[offset] * 256 + bytes[offset + 1];

function countRecord(record, counts, writers) {
  const type = record[5];
  const hasSubtype = SMF.hasSubtype(record);
  if (record.length < (hasSubtype ? 24 : 18)) throw new Error("Short SMF header.");
  const subtype = hasSubtype ? u16(record, 22) : null;
  const key = type + "/" + subtype;
  if (!counts.has(key)) {
    if (counts.size >= MAX_KEYS) throw new Error("More than 4,096 type and subtype combinations. Split the capture.");
    counts.set(key, {type, subtype, key, records: 0, bytes: 0});
  }
  const row = counts.get(key);
  row.records++;
  row.bytes += record.length;
  if (writers && type === 70 && subtype === 1) {
    const sid = SMF.writerSid(record);
    if (!writers.has(sid) && writers.size >= MAX_KEYS) throw new Error("More than 4,096 writer IDs. Split the capture.");
    writers.set(sid, (writers.get(sid) || 0) + 1);
  }
  return key;
}

// Standard SMF hundredths since midnight and packed 0cyydddF date.
// Some synthetic records leave the clock and date fields entirely blank.
function timestamp(data, start) {
  if (data.length < start + 10) return false;
  const time = u16(data, start + 2) * 65536 + u16(data, start + 4);
  const a = data[start + 6], b = data[start + 7], c = data[start + 8], d = data[start + 9];
  if (!(time || a || b || c || d)) return null;
  if (time >= 8640000 || a > 9 || b >> 4 > 9 || (b & 15) > 9 ||
      c >> 4 > 9 || (c & 15) > 9 || d >> 4 > 9 || (d & 15) !== 15) return false;
  const year = 1900 + a * 100 + (b >> 4) * 10 + (b & 15);
  const day = (c >> 4) * 100 + (c & 15) * 10 + (d >> 4);
  const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0);
  return day >= 1 && day <= (leap ? 366 : 365);
}

// A confirmed single RDW may have a dual-valid header. Never publish a
// block as an invented record type in a mixed capture.
function possibleBlock(record, fileSize) {
  if (!SMF.looksBlocked(record)) return false;
  if (record.length !== fileSize || record.length < (SMF.hasSubtype(record) ? 24 : 18)) return true;
  const valid = timestamp(record, 4);
  return valid === false || (valid === null && ![30, 70, 72, 89].includes(record[5]));
}

function candidate(blocked, copy) {
  const counts = new Map(), span = new Uint8Array(65535);
  let pending = 0, origin, position, failure, spanned = 0, blocks = 0, blank = 0;
  function record(bytes) {
    const valid = timestamp(bytes, 4);
    if (valid === false) throw new Error("Short or invalid SMF date/time header.");
    if (valid === null) {
      if (![30, 70, 72, 89].includes(bytes[5])) throw new Error("Unrecognized SMF header with blank timestamp.");
      blank++;
    }
    const key = countRecord(bytes, counts);
    copy(key, bytes, position);
  }
  function segment(bytes) {
    const flag = bytes[2];
    if (bytes[3] || flag > 3) throw new Error("Invalid RDW/SDW flags.");
    if (flag < 2 && pending) throw new Error("New record before the last segment.");
    if (!flag) return record(bytes);
    if (flag === 1) {
      origin = position;
      pending = 4;
    } else if (!pending) throw new Error("Continuation without a first segment.");
    if (pending + bytes.length - 4 > span.length) throw new Error("Logical record exceeds 65,535 bytes.");
    span.set(bytes.subarray(4), pending);
    pending += bytes.length - 4;
    if (flag === 2) {
      span[0] = pending >> 8;
      span[1] = pending & 255;
      position = origin;
      record(span.subarray(0, pending));
      pending = 0;
      spanned++;
    }
  }
  function accept(frame, offset) {
    if (failure) return;
    position = offset;
    try {
      if (!blocked) return segment(frame);
      if (frame.length > 32767 || frame[2] || frame[3]) throw new Error("Invalid or extended BDW.");
      for (let pos = 4; pos < frame.length;) {
        position = offset + pos;
        if (pos + 4 > frame.length) throw new Error("Short descriptor inside block.");
        const size = u16(frame, pos);
        if (size < 5 || pos + size > frame.length) throw new Error("Invalid segment length or block boundary.");
        segment(frame.subarray(pos, pos + size));
        pos += size;
      }
      blocks++;
    } catch (error) {
      failure = 'byte offset ' + position + ': ' + error.message;
    }
  }
  function finish() {
    if (!failure && pending) failure = 'byte offset ' + origin + ': Incomplete final spanned record.';
    if (failure) return {failure};
    const rows = [...counts.values()].sort((a,b) => a.type - b.type || a.subtype - b.subtype);
    return {format: blocked ? "BDW" : spanned ? "SDW" : "RDW", blocks, spanned, blank, rows};
  }
  return {accept, finish, get failed() { return !!failure; }};
}

async function diagnose(file, {expected, filtered, size, visit, fileBase = 0, detectOnly, forceBDW = false}) {
  if (!file.size) throw new Error("Empty file at byte offset 0. Check the transfer.");
  if (expected && !(size > 0 && size <= SMF.MAX_BYTES)) throw new Error("Download exceeds 128 MiB.");
  const output = expected && new Uint8Array(size);
  let written = 0;
  // Explicit BDW still validates every block and SMF header. Only Auto
  // needs to rule out a second, unblocked interpretation.
  let firstBlocked;
  const reader = blocked => candidate(blocked, (key, bytes, offset) => {
    if (visit && firstBlocked === blocked) visit(bytes, offset);
    if (!expected || (expected.format === "BDW") !== blocked) return;
    if (filtered && key !== "70/1" && key !== "89/1") return;
    output.set(bytes, written);
    written += bytes.length;
  });
  const stream = forceBDW ? null : reader(false), blocks = reader(true);
  const buffer = new Uint8Array(CHUNK + 65535);
  let read = 0, offset = 0, loss = false, nested = null;
  const reject = message => {
    if (offset !== 0 || !loss) throw new Error(message);
    throw new Error(message + " Possible missing record descriptors. Boundaries cannot be safely reconstructed. " +
      "Use Binary mode and verify SITE RDW succeeded on the same control connection as RETR (including FileZilla).");
  };
  while (read < file.size) {
    const end = Math.min(read + CHUNK, file.size);
    const part = new Uint8Array(await file.slice(read, end).arrayBuffer());
    if (part.length !== end - read) throw new Error("Short read at byte offset " + read + ".");
    buffer.set(part, read - offset);
    const base = offset;
    read = end;
    if (!base) {
      if (u16(buffer, 0) === 0x504b && [0x0304, 0x0506, 0x0708].includes(u16(buffer, 2)))
        throw new Error("ZIP at byte offset 0. Extract the archive and select one SMF file.");
      loss = read >= 14 && timestamp(buffer, 0) === true;
    }
    while (read - offset >= 4) {
      const pos = offset - base, size = u16(buffer, pos);
      if (size < 5) reject("Invalid descriptor length at byte offset " + offset + ".");
      if (read - offset < size) break;
      const frame = buffer.subarray(pos, pos + size);
      if (stream && nested === null && !frame[2] && !frame[3] && !stream.failed && SMF.looksBlocked(frame)) nested = offset;
      if (!offset) firstBlocked = forceBDW || nested === 0;
      stream?.accept(frame, offset);
      blocks.accept(frame, offset);
      if (blocks.failed && (!stream || stream.failed)) break;
      offset += size;
    }
    if (blocks.failed && (!stream || stream.failed)) break;
    buffer.copyWithin(0, offset - base, read - base);
    if (!detectOnly && read < file.size) self.postMessage({progress: fileBase + read});
  }
  const plain = stream?.finish(), physical = blocks.finish();
  if (forceBDW && physical.failure) reject("BDW " + physical.failure);
  if (plain?.failure && physical.failure) reject("RDW/SDW " + plain.failure + " BDW " + physical.failure);
  if (offset !== file.size) reject(visit
    ? `${file.name} at byte offset ${offset}: Truncated record, block or descriptor.`
    : "Truncated record, block or descriptor at byte offset " + offset + ".");
  if (plain && !plain.failure && (!physical.failure || nested !== null))
    reject("Ambiguous framing at byte offset " + (nested ?? 0) + ". Possible BDW inside an apparent RDW. Confirm the source format.");
  const result = plain && !plain.failure ? plain : physical;
  if (visit && firstBlocked !== (result.format === "BDW")) reject("Cannot confirm framing.");
  if (visit || detectOnly) return result.format.toLowerCase();
  if (!expected) return self.postMessage({result});
  if (written !== size || JSON.stringify(result) !== JSON.stringify(expected))
    throw new Error("Capture changed. Diagnose again.");
  self.postMessage({blob: new Blob([output], {type: "application/octet-stream"})});
}
