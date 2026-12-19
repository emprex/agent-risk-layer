/* ENKYRON Mail L04: bounded presentation protocol, never caller-supplied HTML.
 * Legacy style/PNG runs remain supported. Tables contain exact plain-text cells
 * and their runs; the redundant text is checked against the saved draft.
 * This module performs no I/O and grants no permission to send a message.
 */
import {createHash} from 'node:crypto';

export const MAIL_FORMAT_LIMITS = Object.freeze({
  body: 20000, runs: 300, images: 4, tables: 8,
  rows: 20, columns: 8, cells: 400, url: 2048, alternative: 100000
});
const FONTS = ['', 'Arial', 'Georgia', 'Verdana', 'Courier New'];
const SIZES = [0, 10, 11, 12, 14, 16, 18, 24];
const COLORS = ['', '#1565c0', '#00796b', '#873ea8', '#b32636', '#934700', '#475569'];
const CONTROL = /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/;
const BIDI = /[\u202a-\u202e\u2066-\u2069]/;
const escape = s => s.replaceAll('&', '&amp;').replaceAll('<', '&lt;')
  .replaceAll('>', '&gt;').replaceAll('"', '&quot;').replaceAll("'", '&#39;');
const plain = s => escape(s).replace(/\r?\n/g, '<br>');

function checkedText(value, max = MAIL_FORMAT_LIMITS.body) {
  if (typeof value !== 'string' || value.length > max || CONTROL.test(value) ||
      !value.isWellFormed()) throw Error('Invalid email formatting text');
  return value;
}

export function validateMailLink(value) {
  if (typeof value !== 'string' || !value || value.length > MAIL_FORMAT_LIMITS.url ||
      !/^https:\/\//i.test(value) || /[\s<>"\\\x00-\x1f\x7f]/u.test(value) ||
      BIDI.test(value) || /%(?:0[0-9a-f]|1[0-9a-f]|7f)/i.test(value))
    throw Error('Invalid link: use an HTTPS address without credentials or controls');
  let url;
  try { url = new URL(value); } catch { throw Error('Invalid link'); }
  if (url.protocol !== 'https:' || !url.hostname || url.username || url.password ||
      value.split('/')[2].includes('@'))
    throw Error('Invalid link');
  return value;
}

function checkRange(text, a, b, end) {
  if (!Number.isSafeInteger(a) || !Number.isSafeInteger(b) ||
      a < end || b <= a || b > text.length ||
      [a, b].some(p => /[\uDC00-\uDFFF]/.test(text.charAt(p))))
    throw Error('Invalid email style range');
}

function styleCss(style) {
  if (style.length !== 4 || !style.every(Number.isSafeInteger))
    throw Error('Invalid email style');
  const [bits, font, size, color] = style;
  if (bits < 0 || bits > 7 || !Object.hasOwn(FONTS, font) ||
      !Object.hasOwn(SIZES, size) || !Object.hasOwn(COLORS, color))
    throw Error('Invalid email style range');
  const css = [];
  if (bits & 1) css.push('font-weight:bold');
  if (bits & 2) css.push('font-style:italic');
  if (bits & 4) css.push('text-decoration:underline');
  if (font) css.push('font-family:' + FONTS[font]);
  if (size) css.push('font-size:' + SIZES[size] + 'pt');
  if (color) css.push('color:' + COLORS[color]);
  return css.join(';');
}

function checkCell(cell) {
  if (!cell || typeof cell !== 'object' || Array.isArray(cell) ||
      Object.keys(cell).some(key => !['text', 'runs'].includes(key)) ||
      !Object.hasOwn(cell, 'text') || !Object.hasOwn(cell, 'runs') ||
      !Array.isArray(cell.runs)) throw Error('Invalid email table cell');
  checkedText(cell.text);
}

export function tablePlainText(rows) {
  if (!Array.isArray(rows) || rows.length < 1 || rows.length > MAIL_FORMAT_LIMITS.rows ||
      !Array.isArray(rows[0]) || rows[0].length < 1 ||
      rows[0].length > MAIL_FORMAT_LIMITS.columns) throw Error('Invalid email table dimensions');
  const columns = rows[0].length;
  for (const row of rows) {
    if (!Array.isArray(row) || row.length !== columns) throw Error('Invalid email table dimensions');
    row.forEach(checkCell);
  }
  const size = rows.reduce((sum, row) => sum + row.reduce((n, cell) => n + cell.text.length, 0) + 4 + 3 * (columns - 1), rows.length - 1);
  if (size > MAIL_FORMAT_LIMITS.body) throw Error('Email table text is too long');
  // Delimiters preserve even entirely empty edge cells after body_text.trim().
  return rows.map(row => '| ' + row.map(cell => cell.text).join(' | ') + ' |').join('\n');
}

function inlineImage(content, position, state) {
  if (typeof content !== 'string' || content.length > 350000 ||
      state.initialImages + state.attachments.length >= MAIL_FORMAT_LIMITS.images)
    throw Error('Invalid inline image');
  const bytes = Buffer.from(content, 'base64');
  if (bytes.toString('base64') !== content || bytes.length < 45 ||
      bytes.subarray(0, 16).toString('hex') !== '89504e470d0a1a0a0000000d49484452' ||
      bytes.readUInt32BE(16) < 1 || bytes.readUInt32BE(16) > 640 ||
      bytes.readUInt32BE(20) < 1 || bytes.readUInt32BE(20) > 640 ||
      bytes.subarray(-12).toString('hex') !== '0000000049454e44ae426082')
    throw Error('Invalid inline PNG');
  const id = 'img-' + position + '-' + createHash('sha256').update(bytes).digest('hex');
  state.attachments.push({
    filename: 'image-' + (state.initialImages + state.attachments.length) + '.png',
    content, content_id: id, content_type: 'image/png'
  });
  state.changedText = true;
  return '<img alt="Image" style="max-width:100%;height:auto" src="cid:' + id + '">';
}

function render(text, runs, state, base, inCell) {
  checkedText(text);
  if (!Array.isArray(runs) || runs.length > MAIL_FORMAT_LIMITS.runs)
    throw Error('Invalid email formatting');
  let end = 0, html = '', alternative = '';
  const appendPlain = value => {
    if (value.includes('\uFFFC')) throw Error('Missing inline image. Reinsert it before sending.');
    html += plain(value);
    alternative += value;
  };
  for (const run of runs) {
    if (++state.runs > MAIL_FORMAT_LIMITS.runs || !Array.isArray(run))
      throw Error('Invalid email formatting');
    const [a, b, kind] = run;
    checkRange(text, a, b, end);
    appendPlain(text.slice(end, a));
    const value = text.slice(a, b);
    if (kind === 'table') {
      if (inCell || run.length !== 4 || ++state.tables > MAIL_FORMAT_LIMITS.tables)
        throw Error('Invalid email table: nested tables are not supported');
      const rows = run[3];
      const canonical = tablePlainText(rows);
      if (canonical !== value) throw Error('Email table does not match saved text');
      state.cells += rows.length * rows[0].length;
      if (state.cells > MAIL_FORMAT_LIMITS.cells) throw Error('Too many email table cells');
      html += '<table border="1" cellpadding="6" cellspacing="0" style="border-collapse:collapse;width:100%"><tbody>';
      const alternatives = [];
      let cellOffset = base + a;
      for (const row of rows) {
        html += '<tr>';
        const values = [];
        cellOffset += 2;
        for (let index = 0; index < row.length; index++) {
          const cell = row[index];
          const part = render(cell.text, cell.runs, state, cellOffset, true);
          html += '<td style="vertical-align:top;white-space:pre-wrap">' + (part.html || '<br>') + '</td>';
          values.push(part.text);
          cellOffset += cell.text.length + (index + 1 < row.length ? 3 : 2);
        }
        html += '</tr>';
        alternatives.push('| ' + values.join(' | ') + ' |');
        cellOffset += 1;
      }
      html += '</tbody></table>';
      alternative += alternatives.join('\n');
    } else if (kind === 'png') {
      if (run.length !== 4 || b !== a + 1 || value !== '\uFFFC')
        throw Error('Invalid inline image');
      html += inlineImage(run[3], base + a, state);
      alternative += '[Image]';
    } else {
      const explicitLink = kind === 'link';
      if ((!explicitLink && run.length !== 6) || (explicitLink && run.length !== 8))
        throw Error('Invalid email style');
      const style = explicitLink ? run.slice(4) : run.slice(2);
      const css = styleCss(style);
      if (value.includes('\uFFFC')) throw Error('Missing inline image. Reinsert it before sending.');
      let body = plain(value);
      if (explicitLink) {
        const href = validateMailLink(run[3]);
        if (!value.trim() || /[\r\n\u2028\u2029]/.test(value)) throw Error('Invalid link label');
        body = '<a href="' + escape(href) + '" title="' + escape(href) + '">' + body + '</a>';
        alternative += value === href ? value : value + ' <' + href + '>';
        state.changedText ||= value !== href;
      } else {
        // Preserve the legacy underlined-address representation byte for byte.
        if ((style[0] & 4) && /^https:\/\/[^\s<>"\\]+$/.test(value)) {
          validateMailLink(value);
          body = '<a href="' + escape(value) + '">' + body + '</a>';
        }
        alternative += value;
      }
      html += '<span style="' + css + '">' + body + '</span>';
    }
    end = b;
    if (alternative.length > MAIL_FORMAT_LIMITS.alternative)
      throw Error('Email text alternative is too long');
  }
  appendPlain(text.slice(end));
  if (alternative.length > MAIL_FORMAT_LIMITS.alternative)
    throw Error('Email text alternative is too long');
  return {html, text: alternative};
}

export function renderMailFormatting(text, runs, attachments = []) {
  checkedText(text);
  if (!Array.isArray(runs) || !runs.length || !Array.isArray(attachments) ||
      attachments.length > MAIL_FORMAT_LIMITS.images) throw Error('Invalid email formatting');
  const state = {runs: 0, tables: 0, cells: 0, attachments: [],
    initialImages: attachments.length, changedText: false};
  const result = render(text, runs, state, 0, false);
  attachments.push(...state.attachments);
  return {html: '<div style="white-space:pre-wrap">' + result.html + '</div>',
    text: result.text, changedText: state.changedText};
}
