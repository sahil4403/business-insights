(function () {
  'use strict';

  var ICON = '<svg class="inr-ic" viewBox="0 0 24 24" width="1em" height="1em" ' +
    'fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" ' +
    'stroke-linejoin="round" role="img" aria-label="Rupee" focusable="false">' +
    '<path d="m14 20-8-8h4c5.333 0 5.333-8 0-8"/>' +
    '<path d="M6 4h12"/><path d="M6 8h12"/></svg>';

  function toNumber(value) {
    var n = Number(value);
    return isFinite(n) ? n : 0;
  }

  /* Fixed decimal places (default 0) with Indian digit grouping. */
  function inrFormat(value, decimals) {
    var n = toNumber(value);
    var d = (decimals === undefined || decimals === null || decimals === '')
      ? 0
      : parseInt(decimals, 10);
    if (!isFinite(d) || d < 0) d = 0;
    if (d > 4) d = 4;
    if (Math.abs(n) < Math.pow(10, -(d + 1))) n = 0;
    try {
      return n.toLocaleString('en-IN', {
        minimumFractionDigits: d,
        maximumFractionDigits: d
      });
    } catch (e) {
      return n.toFixed(d);
    }
  }

  /* Keep up to 2 decimal places only when needed (rates, live previews). */
  function inrFormatAuto(value) {
    var n = toNumber(value);
    if (Math.abs(n) < 0.00001) n = 0;
    try {
      return n.toLocaleString('en-IN', {
        minimumFractionDigits: 0,
        maximumFractionDigits: 2
      });
    } catch (e) {
      return String(Math.round(n * 100) / 100);
    }
  }

  function inrIcon() {
    return ICON;
  }

  function inrMoneyHtml(value, decimals) {
    return ICON + '<span>' + inrFormat(value, decimals) + '</span>';
  }

  function inrMoneyText(value, decimals) {
    return 'Rs. ' + inrFormat(value, decimals);
  }

  window.inrFormat = inrFormat;
  window.inrFormatAuto = inrFormatAuto;
  window.inrIcon = inrIcon;
  window.inrMoneyHtml = inrMoneyHtml;
  window.inrMoneyText = inrMoneyText;
})();
