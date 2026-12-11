/**
 * Farming in Odisha 2.0 – registration receiver (Google Apps Script)  ·  v3 (fixed)
 *
 * Saves each registration to the "Registrations" tab and, if SEND_EMAIL is true, emails the
 * visitor their registration ID + QR pass. The verification desk (desk.html) uses doGet().
 *
 * WHAT CHANGED IN v3
 *  1. Registrations no longer fail with "Lock timeout" on busy days. The website visitor counter
 *     used to hold the same lock as registrations and check-ins on every page view; it now
 *     waits at most 1.5 s and never blocks a registration. The confirmation email is sent AFTER
 *     the lock is released, so one slow email no longer holds up everyone else.
 *  2. Rows are written and read by COLUMN HEADER NAME, not by fixed position. If someone added,
 *     moved or deleted a column in the sheet, new rows used to land under the wrong headings and
 *     the desk then said "Not registered". That can no longer happen.
 *  3. The desk searches every registrations tab, and if an ID is not under "Registration ID" it
 *     searches the whole tab, so passes already saved in shifted rows are found and checked in.
 *  4. IDs are matched ignoring spaces, case, a leading ', invisible characters and – / — dashes.
 *  5. New checks:  <web app URL>?action=version            → shows that v3 is live
 *                  <web app URL>?action=diag&pin=YOUR_PIN  → tabs, headers, row counts, last IDs
 *
 * IMPORTANT: this must be the ONLY .gs file in the project (delete any other Code/Untitled .gs file),
 * otherwise every request fails with "Identifier ... has already been declared" and the
 * website shows "Failed to fetch".
 *
 * Self-test: choose  selfTest  in the function list at the top of the editor and press ▶ Run.
 * Open View → Logs (Execution log) to read the result.
 *
 * Desk PIN: Project Settings (⚙) → Script properties → DESK_PIN (unchanged).
 *
 * After pasting this code:  Deploy → Manage deployments → ✏️ Edit → Version: "New version" → Deploy.
 * (The web app URL stays the same, so config.js does not need to change.)
 */

const VERSION = 'v3.3-2026-12-11';
const SHEET_NAME = 'Registrations';
const ID_PREFIX = 'FARMODISHA'; // must match ID_PREFIX in index.html
const ID_RE = /^(?:FARMODISHA|FIO26)-[A-Z0-9]{6}$/; // FIO26 kept for early test registrations
const SEND_EMAIL = true; // set to false to stop the confirmation email
const CATEGORIES = ['Guest', 'Visitor', 'Startup'];
const HEADERS = [
  'Timestamp', 'Registration ID', 'Category', 'Email', 'Organisation',
  'Visitor 1', 'Visitor 2', 'Mobile', 'Pass IDs', 'Check-in 1', 'Check-in 2'
];

/* =====================  Helpers  ===================== */

/** Normalises an ID: removes a leading ', spaces, invisible characters; fixes dashes; upper case. */
function normId_(v) {
  return String(v == null ? '' : v)
    .replace(/[​-‍⁠﻿]/g, '')
    .replace(/[‐-―−]/g, '-')
    .replace(/^'/, '')
    .replace(/\s+/g, '')
    .toUpperCase();
}

/** "Check-in 1", "check in 1", "CHECKIN1" → "checkin1". */
function key_(h) {
  return String(h == null ? '' : h).toLowerCase().replace(/[^a-z0-9]/g, '');
}
const HEADER_ALIASES = { regid: 'registrationid', registrationno: 'registrationid', checkedin: 'checkin1',
  organization: 'organisation', mobileno: 'mobile', phone: 'mobile', passid: 'passids' };

/** Header key → column number (1-based) for row 1 of a tab. First match wins. */
function headerMap_(sheet) {
  const lastCol = sheet.getLastColumn();
  const map = {};
  if (lastCol < 1) return map;
  sheet.getRange(1, 1, 1, lastCol).getDisplayValues()[0].forEach(function (h, i) {
    let k = key_(h);
    if (HEADER_ALIASES[k]) k = HEADER_ALIASES[k];
    if (k && !map[k]) map[k] = i + 1;
  });
  return map;
}

/** Makes sure every column in HEADERS exists in row 1 (missing ones are added at the end). */
function ensureHeaders_(sheet) {
  let map = headerMap_(sheet);
  // older sheets called the first check-in column "Checked in": that alias is already mapped
  HEADERS.forEach(function (h) {
    const k = key_(h);
    if (!map[k]) {
      const col = Math.max(sheet.getLastColumn(), 0) + 1;
      sheet.getRange(1, col).setValue(h).setFontWeight('bold').setBackground('#e6f2da');
      map[k] = col;
    }
  });
  return map;
}

/** Returns the Registrations tab (name matched ignoring case/spaces). Creates it / its header row if needed. */
function getSheet_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sheet = ss.getSheetByName(SHEET_NAME);
  if (!sheet) {
    sheet = ss.getSheets().filter(function (s) { return key_(s.getName()) === key_(SHEET_NAME); })[0] || null;
  }
  if (!sheet) sheet = ss.insertSheet(SHEET_NAME);

  const lastRow = sheet.getLastRow();
  const map = headerMap_(sheet);
  if (lastRow === 0) {
    sheet.getRange(1, 1, 1, HEADERS.length).setValues([HEADERS]).setFontWeight('bold').setBackground('#e6f2da');
    sheet.setFrozenRows(1);
  } else if (!map.registrationid) {
    // Row 1 holds a registration (header row lost, e.g. after a sort): push it down, add headers
    const row1 = sheet.getRange(1, 1, 1, Math.max(sheet.getLastColumn(), 1)).getDisplayValues()[0];
    if (row1.some(function (v) { return ID_RE.test(normId_(v)); })) {
      sheet.insertRowBefore(1);
      sheet.getRange(1, 1, 1, HEADERS.length).setValues([HEADERS]).setFontWeight('bold').setBackground('#e6f2da');
      sheet.setFrozenRows(1);
    }
  }
  return sheet;
}

/** All tabs that look like registration lists (have a "Registration ID" header), main tab first. */
function regSheets_() {
  const main = getSheet_();
  const out = [main];
  SpreadsheetApp.getActiveSpreadsheet().getSheets().forEach(function (s) {
    if (s.getSheetId() === main.getSheetId() || s.getName() === VISITOR_SHEET) return;
    if (headerMap_(s).registrationid) out.push(s);
  });
  return out;
}

/**
 * Finds a registration ID. Returns { sheet, row, cols } or null.
 * 1) "Registration ID" column of every registrations tab;
 * 2) anywhere in those tabs (rows written into shifted columns): columns are then
 *    taken from the fixed HEADERS order, starting one column left of the ID.
 */
function findReg_(id) {
  const sheets = regSheets_();
  for (let s = 0; s < sheets.length; s++) {
    const sh = sheets[s];
    const cols = headerMap_(sh);
    const last = sh.getLastRow();
    if (!cols.registrationid || last < 2) continue;
    const ids = sh.getRange(2, cols.registrationid, last - 1, 1).getDisplayValues();
    for (let i = 0; i < ids.length; i++) {
      if (normId_(ids[i][0]) === id) return { sheet: sh, row: i + 2, cols: ensureHeaders_(sh) };
    }
  }
  for (let s = 0; s < sheets.length; s++) {
    const sh = sheets[s];
    const cells = sh.createTextFinder(id.split('-')[1]).matchCase(false).findAll();
    for (let c = 0; c < cells.length; c++) {
      const cell = cells[c];
      if (cell.getRow() < 2 || normId_(cell.getDisplayValue()) !== id) continue;
      const base = cell.getColumn() - 1; // where "Timestamp" would be for a row written in HEADERS order
      const cols = {};
      HEADERS.forEach(function (h, i) { if (base + i >= 1) cols[key_(h)] = base + i; });
      return { sheet: sh, row: cell.getRow(), cols: cols, shifted: true };
    }
  }
  return null;
}

/** Trims text and stops spreadsheet formula injection (values starting with = + - @). */
function clean_(value) {
  const s = String(value || '').trim().slice(0, 200);
  return /^[=+\-@]/.test(s) ? "'" + s : s;
}

function escapeHtml_(s) {
  return String(s).replace(/[&<>"']/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
  });
}

function json_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}

/* =====================  Registration (POST)  ===================== */

function doPost(e) {
  const d = (e && e.parameter) || {};
  const lock = LockService.getScriptLock();
  let result, mail = null;
  try {
    if (!lock.tryLock(25000)) {
      return json_({ ok: false, error: 'The server is busy. Please press Register again.' });
    }
    const sheet = getSheet_();
    const cols = ensureHeaders_(sheet);

    const category = CATEGORIES.indexOf(d.category) > -1 ? d.category : 'Visitor';
    let id = normId_(d.id);
    if (!ID_RE.test(id)) {
      id = ID_PREFIX + '-' + Utilities.getUuid().replace(/-/g, '').slice(0, 6).toUpperCase();
    }

    // Retry-safe: if this ID is already saved (any tab), do not add a second row.
    if (findReg_(id)) {
      result = { ok: true, id: id };
    } else {
      const v1 = clean_(d.visitor1);
      const v2 = clean_(d.visitor2);
      const mobile = String(d.mobile || '').replace(/\D/g, '');
      const values = {
        timestamp: new Date(),
        registrationid: id,
        category: category,
        email: clean_(d.email),
        organisation: clean_(d.org),
        visitor1: v1,
        visitor2: v2,
        mobile: mobile ? "'" + mobile : '',
        passids: v2 ? id + '-1, ' + id + '-2' : id + '-1',
        checkin1: '',
        checkin2: ''
      };
      // Build the row by header position, so it always lines up with the sheet's own columns
      const width = Math.max(sheet.getLastColumn(), HEADERS.length);
      const row = new Array(width).fill('');
      Object.keys(values).forEach(function (k) { if (cols[k]) row[cols[k] - 1] = values[k]; });
      sheet.appendRow(row);
      SpreadsheetApp.flush(); // make sure the row is written before we answer
      CacheService.getScriptCache().remove('public_counts');

      result = { ok: true, id: id };
      if (SEND_EMAIL && /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(String(d.email || '').trim())) {
        mail = [String(d.email).trim(), id, category, clean_(d.org), [v1, v2].filter(String)];
      }
    }
  } catch (err) {
    console.error(err);
    result = { ok: false, error: String(err && err.message || err) };
  } finally {
    try { lock.releaseLock(); } catch (x) {}
  }

  // Email is sent after the lock is released, so it never slows down other registrations / the desk
  if (mail) {
    try { sendPassEmail_.apply(null, mail); }
    catch (mailErr) { console.error('Email failed for ' + mail[1] + ': ' + mailErr); } // registration is still saved
  }
  return json_(result);
}

/** Confirmation email with one QR per visitor (QR images from quickchart.io). */
function sendPassEmail_(to, id, category, org, visitors) {
  const passes = visitors.map(function (name, i) {
    const code = id + '-' + (i + 1);
    const qr = 'https://quickchart.io/qr?size=220&margin=2&text=' + encodeURIComponent(code);
    return '<td style="padding:10px;text-align:center;vertical-align:top">' +
      '<img src="' + qr + '" width="180" height="180" alt="QR ' + code + '" style="display:block;margin:0 auto">' +
      '<div style="font:700 16px monospace;margin-top:8px">' + code + '</div>' +
      '<div style="font:14px Arial;color:#52665a">' + escapeHtml_(String(name).replace(/^'/, '')) + '</div></td>';
  }).join('');

  const html =
    '<div style="font-family:Arial,sans-serif;max-width:560px;margin:auto;color:#15301f">' +
    '<div style="background:#0f3d22;color:#fff;padding:20px 24px;border-radius:12px 12px 0 0">' +
    '<div style="font:700 22px Georgia,serif">Farming in Odisha 2.0</div>' +
    '<div style="font-size:14px;color:#cfe6d3">11 &amp; 12 December 2026 · UCCIL, Bhubaneswar</div></div>' +
    '<div style="border:1px solid #dbe8d5;border-top:0;padding:20px 24px;border-radius:0 0 12px 12px">' +
    '<p>Your registration is confirmed.</p>' +
    '<p><b>Registration ID:</b> ' + id + '<br><b>Category:</b> ' + category +
    (org ? '<br><b>Organisation:</b> ' + escapeHtml_(org.replace(/^'/, '')) : '') + '</p>' +
    '<table role="presentation" style="margin:8px auto"><tr>' + passes + '</tr></table>' +
    '<p style="font-size:14px;color:#52665a">Show this QR code at the registration desk. ' +
    'Day 1 starts 11 Dec at 10:00 AM, Day 2 on 12 Dec at 10:30 AM, Conference Hall, UCCIL, Bhubaneswar.</p>' +
    '<p style="font-size:13px;color:#52665a">Queries: +91 94370 03344 · marutimedia13@gmail.com</p></div></div>';

  MailApp.sendEmail({
    to: to,
    subject: 'Your entry pass – Farming in Odisha 2.0 (' + id + ')',
    htmlBody: html,
    name: 'Farming in Odisha 2.0'
  });
}


/* =====================  GET router  ===================== */

/**
 * Public:  ?action=counts | visit | version
 * PIN:     ?action=passes | diag | ping | stats | checkins | verify | checkin  (&pin=...&code=FARMODISHA-XXXXXX-1)
 */
function doGet(e) {
  try {
    const p = (e && e.parameter) || {};
    if (p.action === 'version') return json_({ ok: true, version: VERSION });
    if (p.action === 'counts') return json_(publicCounts_());
    if (p.action === 'visit') return json_(visit_(p));
    if (p.action === 'passes') return startupPasses_(p);
    if (p.action === 'diag') return diag_(p);
    return deskGet_(p);
  } catch (err) {
    console.error(err);
    return json_({ ok: false, error: 'server_error', message: String(err && err.message || err) });
  }
}

function pinError_(p) {
  const pin = PropertiesService.getScriptProperties().getProperty('DESK_PIN');
  if (!pin) return json_({ ok: false, error: 'not_configured' });
  if (String(p.pin || '').trim() !== String(pin).trim()) return json_({ ok: false, error: 'bad_pin' });
  return null;
}

/** Health check for the organisers (PIN needed): what the script actually sees. */
function diag_(p) {
  const bad = pinError_(p); if (bad) return bad;
  const main = getSheet_();
  const tabs = SpreadsheetApp.getActiveSpreadsheet().getSheets().map(function (s) {
    const cols = headerMap_(s);
    const last = s.getLastRow();
    let lastIds = [];
    if (cols.registrationid && last >= 2) {
      const n = Math.min(5, last - 1);
      lastIds = s.getRange(last - n + 1, cols.registrationid, n, 1).getDisplayValues().map(function (r) { return r[0]; });
    }
    return {
      name: s.getName(), isMain: s.getSheetId() === main.getSheetId(), rows: Math.max(last - 1, 0),
      headers: last ? s.getRange(1, 1, 1, Math.max(s.getLastColumn(), 1)).getDisplayValues()[0] : [],
      lastIds: lastIds
    };
  });
  const out = { ok: true, version: VERSION, spreadsheet: SpreadsheetApp.getActiveSpreadsheet().getName(), tabs: tabs };
  if (p.code) {
    const m = normId_(p.code).match(/^((?:FARMODISHA|FIO26)-[A-Z0-9]{6})/);
    const f = m && findReg_(m[1]);
    out.lookup = f ? { tab: f.sheet.getName(), row: f.row, shifted: !!f.shifted } : 'not found';
  }
  return json_(out);
}

/**
 * Returns registration data for the local pass-PDF generator.
 * GET ?action=passes&pin=...&category=Startup
 */
function startupPasses_(p) {
  const bad = pinError_(p); if (bad) return bad;
  const requestedCategory = String(p.category || '').trim();
  if (requestedCategory && CATEGORIES.indexOf(requestedCategory) === -1) {
    return json_({ ok: false, error: 'invalid_category', allowed: CATEGORIES });
  }
  const items = [];
  regSheets_().forEach(function (sheet) {
    const cols = headerMap_(sheet);
    const last = sheet.getLastRow();
    if (last < 2 || !cols.registrationid || !cols.visitor1) return;
    const rows = sheet.getRange(2, 1, last - 1, sheet.getLastColumn()).getDisplayValues();
    const get = function (row, k) { return cols[k] ? String(row[cols[k] - 1] || '').replace(/^'/, '').trim() : ''; };
    rows.forEach(function (row) {
      const id = normId_(get(row, 'registrationid'));
      const visitor1 = get(row, 'visitor1');
      const category = get(row, 'category');
      if (!id || !visitor1) return;
      if (requestedCategory && category !== requestedCategory) return;
      items.push({
        'Registration ID': id,
        'Category': category,
        'Organisation': get(row, 'organisation'),
        'Visitor 1': visitor1,
        'Visitor 2': get(row, 'visitor2')
      });
    });
  });
  return json_({ ok: true, items: items });
}


/* =====================  Verification desk  ===================== */

function deskGet_(p) {
  const bad = pinError_(p); if (bad) return bad;

  if (p.action === 'ping') { getSheet_(); return json_({ ok: true, version: VERSION }); }
  if (p.action === 'stats') return json_(Object.assign({ ok: true }, stats_()));
  if (p.action === 'checkins') return json_({ ok: true, items: checkins_() });

  const code = normId_(p.code);
  const m = code.match(/^((?:FARMODISHA|FIO26)-[A-Z0-9]{6})(?:-([12]))?$/);
  if (!m) return json_({ ok: false, error: 'invalid_code', code: code });
  const id = m[1];
  const n = Number(m[2] || 1);

  const found = findReg_(id);
  if (!found) return json_({ ok: false, error: 'not_found', code: code });

  const writing = p.action === 'checkin';
  const lock = LockService.getScriptLock();
  if (writing && !lock.tryLock(15000)) {
    return json_({ ok: false, error: 'busy', message: 'Server busy, scan again.' });
  }
  try {
    const sh = found.sheet, cols = found.cols, row = found.row;
    const width = Math.max(sh.getLastColumn(), Math.max.apply(null, Object.keys(cols).map(function (k) { return cols[k]; })));
    const v = sh.getRange(row, 1, 1, width).getValues()[0];
    const get = function (k) { return cols[k] ? v[cols[k] - 1] : ''; };
    const visitor2 = String(get('visitor2') || '').replace(/^'/, '');
    if (n === 2 && !visitor2) return json_({ ok: false, error: 'not_found', code: code, message: 'This registration has only one visitor.' });

    const checkCol = cols['checkin' + n];
    let checkedAt = checkCol ? v[checkCol - 1] : '';
    let status = checkedAt ? 'already' : 'valid';
    if (writing && !checkedAt && checkCol) {
      checkedAt = new Date();
      sh.getRange(row, checkCol).setValue(checkedAt);
      SpreadsheetApp.flush();
      status = 'checked_in';
    }
    const mobile = String(get('mobile') || '').replace(/\D/g, '');
    return json_({
      ok: true,
      status: status,
      code: id + '-' + n,
      id: id,
      n: n,
      of: visitor2 ? 2 : 1,
      name: String(n === 2 ? visitor2 : get('visitor1') || '').replace(/^'/, ''),
      category: String(get('category') || ''),
      org: String(get('organisation') || '').replace(/^'/, ''),
      mobile: mobile ? 'xxxxxx' + mobile.slice(-4) : '',
      registeredAt: get('timestamp') || '',
      checkedInAt: checkedAt || ''
    });
  } finally {
    if (writing) { try { lock.releaseLock(); } catch (x) {} }
  }
}

/**
 * Gives a reader for one sheet row. Normal rows are read by header name. A row whose ID is not
 * under "Registration ID" (saved by the old script after columns were moved) is read in the
 * fixed HEADERS order, starting one column left of where its ID sits.
 */
function rowView_(v, cols) {
  if (cols.registrationid && ID_RE.test(normId_(v[cols.registrationid - 1]))) {
    return function (k) { return cols[k] ? v[cols[k] - 1] : ''; };
  }
  for (let c = 0; c < v.length; c++) {
    if (ID_RE.test(normId_(v[c]))) {
      const base = c - 1, idx = {};
      HEADERS.forEach(function (h, i) { idx[key_(h)] = base + i; });
      return function (k) { const i = idx[k]; return i >= 0 && i < v.length ? v[i] : ''; };
    }
  }
  return null;
}

/** Reads every registrations tab: one entry per row that has an ID (shifted rows included). */
function allRows_() {
  const out = [];
  regSheets_().forEach(function (sh) {
    const cols = ensureHeaders_(sh);
    const last = sh.getLastRow();
    if (last < 2) return;
    sh.getRange(2, 1, last - 1, sh.getLastColumn()).getValues().forEach(function (v) {
      const get = rowView_(v, cols);
      if (!get) return;
      out.push({ id: normId_(get('registrationid')), get: get });
    });
  });
  return out;
}

/** Totals for the desk header: passes issued and passes checked in, per category. */
function stats_() {
  const out = { passes: 0, checkedIn: 0, byCategory: {} };
  allRows_().forEach(function (r) {
    const cat = String(r.get('category') || 'Visitor');
    const c = out.byCategory[cat] || (out.byCategory[cat] = { passes: 0, checkedIn: 0 });
    const people = r.get('visitor2') ? 2 : 1;
    for (let i = 1; i <= people; i++) {
      out.passes++; c.passes++;
      if (r.get('checkin' + i)) { out.checkedIn++; c.checkedIn++; }
    }
  });
  return out;
}

/** Everyone already checked in, newest first: one item per pass. */
function checkins_() {
  const items = [];
  allRows_().forEach(function (r) {
    const v2 = String(r.get('visitor2') || '').replace(/^'/, '');
    const people = v2 ? 2 : 1;
    for (let i = 1; i <= people; i++) {
      const at = r.get('checkin' + i);
      if (!at) continue;
      items.push({
        code: r.id + '-' + i,
        n: i,
        of: people,
        name: String(i === 2 ? v2 : r.get('visitor1') || '').replace(/^'/, ''),
        category: String(r.get('category') || ''),
        org: String(r.get('organisation') || '').replace(/^'/, ''),
        at: at instanceof Date ? at.toISOString() : String(at)
      });
    }
  });
  items.sort(function (a, b) { return new Date(b.at) - new Date(a.at); });
  return items;
}


/* =====================  Public counts  ===================== */

/**
 *  - Guest / Visitor: number of people (passes)
 *  - Startup: number of COMPANIES (unique organisation names), not team members
 * Cached for 60 seconds so a busy page doesn't read the sheet on every visit.
 */
function publicCounts_() {
  const cache = CacheService.getScriptCache();
  const hit = cache.get('public_counts');
  if (hit) return JSON.parse(hit);

  const out = { ok: true, total: 0, registrations: 0, byCategory: {} };
  CATEGORIES.forEach(function (c) { out.byCategory[c] = 0; });
  const startups = {};
  allRows_().forEach(function (r, idx) {
    if (!String(r.get('visitor1') || '').trim()) return;
    const raw = String(r.get('category') || '').trim();
    const cat = CATEGORIES.indexOf(raw) > -1 ? raw : 'Visitor';
    out.registrations++;
    if (cat === 'Startup') {
      startups[companyKey_(r.get('organisation')) || ('row' + idx)] = true;
    } else {
      out.byCategory[cat] += String(r.get('visitor2') || '').trim() ? 2 : 1;
    }
  });
  out.byCategory.Startup = Object.keys(startups).length;
  out.total = CATEGORIES.reduce(function (sum, c) { return sum + out.byCategory[c]; }, 0);
  out.updatedAt = new Date().toISOString();
  cache.put('public_counts', JSON.stringify(out), 60);
  return out;
}

/** "AgroNova Pvt. Ltd." and "agronova private limited" become the same key: "agronova". */
function companyKey_(name) {
  return String(name || '')
    .toLowerCase()
    .replace(/^'/, '')
    .replace(/&/g, ' and ')
    .replace(/[^a-z0-9\s]/g, ' ')
    .replace(/\b(pvt|private|ltd|limited|llp|inc|co|company|opc)\b/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}


/* =====================  Website visitor counter  ===================== */
/*
 * GET ?action=visit&vid=<random browser id>&new=1|0&count=1|0
 * It never makes a registration or a check-in wait: if the lock is busy, this visit is simply
 * not counted. Totals live in Script properties (VISITORS, VISITS, VISITS_yyyy-MM-dd).
 */
const VISITOR_SHEET = 'Visitors';
const VISITOR_HEADERS = ['First visit', 'Visitor ID', 'Device', 'Came from'];

function visit_(p) {
  const props = PropertiesService.getScriptProperties();
  const tz = Session.getScriptTimeZone() || 'Asia/Kolkata';
  const todayKey = 'VISITS_' + Utilities.formatDate(new Date(), tz, 'yyyy-MM-dd');
  const vid = String(p.vid || '').toLowerCase();
  let count = /^[a-z0-9]{12,40}$/.test(vid) && p.count === '1' &&
    !/bot|crawl|spider|slurp|preview|headless|lighthouse/i.test(String(p.d || ''));

  const cache = CacheService.getScriptCache();
  if (count) {
    if (cache.get('vis_' + vid)) count = false;
    else cache.put('vis_' + vid, '1', 1800);
  }

  let isNew = false;
  if (count) {
    const lock = LockService.getScriptLock();
    if (lock.tryLock(1500)) {           // short wait only – registrations come first
      try {
        isNew = p['new'] === '1' && !cache.get('new_' + vid);
        const update = {
          VISITORS: String((Number(props.getProperty('VISITORS')) || 0) + (isNew ? 1 : 0)),
          VISITS: String((Number(props.getProperty('VISITS')) || 0) + 1)
        };
        update[todayKey] = String((Number(props.getProperty(todayKey)) || 0) + 1);
        props.setProperties(update);
        if (isNew) cache.put('new_' + vid, '1', 21600);
      } finally {
        lock.releaseLock();
      }
    }
  }
  if (isNew) {
    try {
      visitorSheet_().appendRow([new Date(), vid, clean_(String(p.d || '').slice(0, 60)), clean_(String(p.r || 'Direct').slice(0, 200))]);
    } catch (x) { console.error(x); }
  }

  return {
    ok: true,
    visitors: Number(props.getProperty('VISITORS')) || 0,
    visits: Number(props.getProperty('VISITS')) || 0,
    today: Number(props.getProperty(todayKey)) || 0
  };
}

function visitorSheet_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sheet = ss.getSheetByName(VISITOR_SHEET);
  if (!sheet) {
    sheet = ss.insertSheet(VISITOR_SHEET);
    sheet.getRange(1, 1, 1, VISITOR_HEADERS.length).setValues([VISITOR_HEADERS]).setFontWeight('bold').setBackground('#e6f2da');
    sheet.setFrozenRows(1);
  }
  return sheet;
}


/* =====================  Self-test (run from the editor)  ===================== */
/**
 * Select "selfTest" in the editor toolbar and press Run. It checks the sheet, counts the
 * registrations, and looks up the ID in TEST_ID. Nothing is changed except adding missing headers.
 */
const TEST_ID = 'FARMODISHA-CAKU4C';
function selfTest() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  console.log('Version: ' + VERSION);
  console.log('Spreadsheet: ' + ss.getName() + '  ' + ss.getUrl());
  console.log('DESK_PIN set: ' + !!PropertiesService.getScriptProperties().getProperty('DESK_PIN'));
  regSheets_().forEach(function (s) {
    console.log('Tab "' + s.getName() + '": ' + Math.max(s.getLastRow() - 1, 0) + ' rows; headers: ' +
      s.getRange(1, 1, 1, Math.max(s.getLastColumn(), 1)).getDisplayValues()[0].join(' | '));
  });
  CacheService.getScriptCache().remove('public_counts');
  console.log('Public counts: ' + JSON.stringify(publicCounts_()));
  const f = findReg_(normId_(TEST_ID));
  console.log(TEST_ID + ': ' + (f ? 'FOUND in tab "' + f.sheet.getName() + '" row ' + f.row + (f.shifted ? ' (shifted columns)' : '') : 'NOT FOUND in this spreadsheet'));
  console.log('Web app URL of this deployment: ' + ScriptApp.getService().getUrl());
}


/* =====================  Repair shifted rows (run once from the editor)  ===================== */
/**
 * Select "fixShiftedRows" and press Run. It first copies the Registrations tab to a backup tab,
 * then moves every row that the old script saved into the wrong columns back under the right
 * headers. Rows that are already correct are not touched.
 */
function fixShiftedRows() {
  const lock = LockService.getScriptLock();
  lock.waitLock(30000);
  try {
    const sheet = getSheet_();
    const cols = ensureHeaders_(sheet);
    const last = sheet.getLastRow();
    if (last < 2) { console.log('No rows.'); return; }
    const width = sheet.getLastColumn();
    const data = sheet.getRange(2, 1, last - 1, width).getValues();
    let fixed = 0;
    const out = data.map(function (v) {
      if (ID_RE.test(normId_(v[cols.registrationid - 1]))) return v;     // already correct
      const get = rowView_(v, cols);
      if (!get) return v;                                                 // empty / unknown row
      const row = new Array(width).fill('');
      HEADERS.forEach(function (h) { const k = key_(h); if (cols[k]) row[cols[k] - 1] = get(k); });
      fixed++;
      return row;
    });
    if (!fixed) { console.log('Nothing to fix: every row is already under the right headers.'); return; }
    sheet.copyTo(SpreadsheetApp.getActiveSpreadsheet())
      .setName(SHEET_NAME + ' backup ' + Utilities.formatDate(new Date(), 'Asia/Kolkata', 'dd-MMM HH:mm'));
    sheet.getRange(2, 1, out.length, width).setValues(out);
    SpreadsheetApp.flush();
    CacheService.getScriptCache().remove('public_counts');
    console.log('Fixed ' + fixed + ' row(s). A backup tab was made first.');
  } finally {
    lock.releaseLock();
  }
}


/* =====================  Merge registrations from the other spreadsheet  ===================== */
/**
 * Some browsers sent registrations to an OLD Apps Script copy, which saved them in another
 * spreadsheet. To copy them here:
 *   1. Open that other spreadsheet (search Google Drive for a pass ID such as CAKU4C) and copy its URL.
 *   2. Paste the URL between the quotes below, save, choose "mergeOtherSheet" and press Run.
 * Only IDs that are not already here are copied (check-in times included). Safe to run again.
 */
const OTHER_SHEET_URL = '';
function mergeOtherSheet() {
  if (!OTHER_SHEET_URL) throw new Error('Paste the other spreadsheet URL into OTHER_SHEET_URL first.');
  const src = SpreadsheetApp.openByUrl(OTHER_SHEET_URL);
  if (src.getId() === SpreadsheetApp.getActiveSpreadsheet().getId()) throw new Error('That is this same spreadsheet.');
  const lock = LockService.getScriptLock();
  lock.waitLock(30000);
  try {
    const dest = getSheet_();
    const dcols = ensureHeaders_(dest);
    const have = {};
    allRows_().forEach(function (r) { have[r.id] = true; });
    const width = Math.max(dest.getLastColumn(), HEADERS.length);
    const add = [];
    src.getSheets().forEach(function (sh) {
      if (sh.getName() === VISITOR_SHEET || sh.getLastRow() < 2) return;
      const cols = headerMap_(sh);
      sh.getRange(2, 1, sh.getLastRow() - 1, Math.max(sh.getLastColumn(), 1)).getValues().forEach(function (v) {
        const get = rowView_(v, cols);
        if (!get) return;
        const id = normId_(get('registrationid'));
        if (!ID_RE.test(id) || have[id]) return;
        have[id] = true;
        const row = new Array(width).fill('');
        HEADERS.forEach(function (h) { const k = key_(h); if (dcols[k]) row[dcols[k] - 1] = k === 'registrationid' ? id : get(k); });
        add.push(row);
      });
    });
    if (!add.length) { console.log('Nothing new: every registration there is already here.'); return; }
    const start = dest.getLastRow() + 1;
    const need = start + add.length - 1 - dest.getMaxRows();
    if (need > 0) dest.insertRowsAfter(dest.getMaxRows(), need);
    dest.getRange(start, 1, add.length, width).setValues(add);
    SpreadsheetApp.flush();
    CacheService.getScriptCache().remove('public_counts');
    console.log('Copied ' + add.length + ' registration(s): ' + add.map(function (r) { return r[dcols.registrationid - 1]; }).join(', '));
  } finally {
    lock.releaseLock();
  }
}
